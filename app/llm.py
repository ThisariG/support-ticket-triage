"""Amazon Bedrock client for the foundation model (Converse API + guardrail).

Every failure is turned into an LLMError with a short `kind`, so the caller
can fall back safely without knowing anything about botocore.
"""

from __future__ import annotations

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError

from app.prompts import SYSTEM_PROMPT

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


class LLMError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__("%s: %s" % (kind, detail) if detail else kind)
        self.kind = kind
        self.detail = detail


class BedrockLLM:
    def __init__(self, model_id: str, region: str, guardrail_id: str | None = None,
                 guardrail_version: str | None = None, timeout_seconds: float = 15,
                 max_tokens: int = 600, client=None):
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
        """messages: [{"role": "user"|"assistant", "content": [{"text": "..."}]}]"""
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
