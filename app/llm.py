"""Foundation model clients: Gemini API (default) and Amazon Bedrock (optional).

Both expose `complete(messages) -> str` and turn every failure into an LLMError
with a short `kind`, so the caller can fall back safely without knowing
anything about the provider's SDK. `messages` use one shape for both:
[{"role": "user" | "assistant", "content": [{"text": "..."}]}]
"""

from __future__ import annotations

from app.prompts import SYSTEM_PROMPT

# Bedrock error codes -> our kinds
ERROR_KINDS = {
    "ThrottlingException": "throttled",
    "ServiceUnavailableException": "unavailable",
    "InternalServerException": "unavailable",
    "ModelTimeoutException": "timeout",
    "ModelNotReadyException": "unavailable",
    "AccessDeniedException": "access_denied",
    "ResourceNotFoundException": "model_not_found",
    "ValidationException": "bad_request",
}

# Gemini finish reasons that mean "a safety filter stopped this reply"
GEMINI_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "MODEL_ARMOR",
                  "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT"}
GEMINI_OK = {"STOP", "FINISH_REASON_UNSPECIFIED", ""}
GEMINI_HARM_CATEGORIES = ["HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH",
                          "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT"]


class LLMError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__("%s: %s" % (kind, detail) if detail else kind)
        self.kind = kind
        self.detail = detail


# --------------------------------------------------------------------- Gemini

def _http_errors():
    """Timeout and other transport errors from httpx or httpx2 (newer google-genai uses httpx2)."""
    timeouts, others = [], []
    for name in ("httpx", "httpx2"):
        try:
            module = __import__(name)
        except ImportError:
            continue
        timeouts.append(module.TimeoutException)
        others.append(module.HTTPError)
    return tuple(timeouts), tuple(others)


def gemini_error_kind(code: int | None, status: str | None, message: str | None) -> str:
    code, status, message = code or 0, (status or "").upper(), (message or "").lower()
    if code == 429 or status == "RESOURCE_EXHAUSTED":
        return "throttled"
    if code == 504 or status == "DEADLINE_EXCEEDED":
        return "timeout"
    if code >= 500:
        return "unavailable"
    if code in (401, 403) or status in ("PERMISSION_DENIED", "UNAUTHENTICATED") or "api key" in message:
        return "access_denied"
    if code == 404 or status == "NOT_FOUND":
        return "model_not_found"
    if status == "FAILED_PRECONDITION":       # e.g. the free tier is not offered for this request
        return "access_denied"
    return "bad_request"


def _enum_name(value) -> str:
    if value is None:
        return ""
    return getattr(value, "name", None) or str(value).rsplit(".", 1)[-1]


class GeminiLLM:
    """Gemini API (Google AI Studio). JSON-only replies, Google's safety filters, timeout and retries."""

    def __init__(self, model_id: str, api_key: str | None = None, timeout_seconds: float = 15,
                 max_tokens: int = 2048, thinking_level: str | None = None, client=None):
        from google.genai import types

        self.model_id = model_id
        self.types = types
        self.max_tokens = max_tokens          # Gemini counts any "thinking" tokens in this budget too
        self.thinking_level = thinking_level
        if client is None:
            from google import genai
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
                timeout=max(1, int(timeout_seconds * 1000)),                        # milliseconds
                retry_options=types.HttpRetryOptions(attempts=3, initial_delay=1, max_delay=4),  # 408/429/5xx
            ))
        self.client = client
        self.timeout_errors, self.transport_errors = _http_errors()

    def build_config(self):
        types = self.types
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0,
            max_output_tokens=self.max_tokens,
            response_mime_type="application/json",
            safety_settings=[types.SafetySetting(category=category, threshold="BLOCK_MEDIUM_AND_ABOVE")
                             for category in GEMINI_HARM_CATEGORIES],
        )
        if self.thinking_level:
            config.thinking_config = types.ThinkingConfig(thinking_level=self.thinking_level.upper())
        return config

    def complete(self, messages: list[dict]) -> str:
        from google.genai import errors

        contents = [{"role": "model" if m["role"] == "assistant" else "user",
                     "parts": [{"text": block["text"]} for block in m["content"] if "text" in block]}
                    for m in messages]
        try:
            response = self.client.models.generate_content(model=self.model_id, contents=contents,
                                                           config=self.build_config())
        except errors.APIError as error:
            raise LLMError(gemini_error_kind(error.code, error.status, error.message),
                           "%s %s" % (error.code, error.status)) from error
        except self.timeout_errors as error:
            raise LLMError("timeout", type(error).__name__) from error
        except self.transport_errors as error:
            raise LLMError("unavailable", type(error).__name__) from error

        feedback = getattr(response, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise LLMError("guardrail_intervened", "input (%s)" % _enum_name(feedback.block_reason))
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            raise LLMError("empty_reply")
        finish = _enum_name(getattr(candidates[0], "finish_reason", None))
        if finish in GEMINI_BLOCKED:
            raise LLMError("guardrail_intervened", "output (%s)" % finish)
        if finish == "MAX_TOKENS":
            raise LLMError("truncated", "reply hit max_output_tokens")
        if finish not in GEMINI_OK:
            raise LLMError("unexpected_finish", finish)
        content = getattr(candidates[0], "content", None)
        parts = getattr(content, "parts", None) or []
        text = "".join(p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False))
        if not text.strip():
            raise LLMError("empty_reply")
        return text.strip()


# -------------------------------------------------------------------- Bedrock

class BedrockLLM:
    """Amazon Bedrock Converse API + guardrail. Kept for accounts whose Bedrock quotas allow it."""

    def __init__(self, model_id: str, region: str, guardrail_id: str | None = None,
                 guardrail_version: str | None = None, timeout_seconds: float = 15,
                 max_tokens: int = 600, client=None):
        import boto3
        from botocore.config import Config

        self.model_id = model_id
        self.guardrail = None
        if guardrail_id and guardrail_version:
            self.guardrail = {"guardrailIdentifier": guardrail_id, "guardrailVersion": guardrail_version,
                              "trace": "enabled"}
        self.max_tokens = max_tokens
        self.client = client or boto3.client(
            "bedrock-runtime", region_name=region,
            config=Config(connect_timeout=3, read_timeout=timeout_seconds,
                          retries={"max_attempts": 3, "mode": "standard"}),  # retries throttling/5xx
        )

    def complete(self, messages: list[dict]) -> str:
        from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError

        request = {
            "modelId": self.model_id,
            "system": [{"text": SYSTEM_PROMPT}],
            "messages": messages,
            "inferenceConfig": {"maxTokens": self.max_tokens, "temperature": 0},
        }
        if self.guardrail:
            request["guardrailConfig"] = self.guardrail
        try:
            response = self.client.converse(**request)
        except (ReadTimeoutError, ConnectTimeoutError) as error:
            raise LLMError("timeout", str(error)) from error
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "")
            raise LLMError(ERROR_KINDS.get(code, "client_error"), code) from error
        except BotoCoreError as error:
            raise LLMError("unavailable", type(error).__name__) from error

        if response.get("stopReason") == "guardrail_intervened":
            raise LLMError("guardrail_intervened", _guardrail_side(response))
        if response.get("stopReason") == "max_tokens":
            raise LLMError("truncated", "reply hit maxTokens")
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        text = "".join(block.get("text", "") for block in blocks).strip()
        if not text:
            raise LLMError("empty_reply")
        return text


def _guardrail_side(response: dict) -> str:
    trace = response.get("trace", {}).get("guardrail", {})
    if trace.get("inputAssessment"):
        return "input"
    if trace.get("outputAssessments"):
        return "output"
    return "unknown"