"""GeminiLLM against a stand-in client built from the SDK's own response types (no network)."""

from __future__ import annotations

import pytest
from google.genai import errors, types

from app.llm import GeminiLLM, LLMError, _http_errors, gemini_error_kind
from app.prompts import SYSTEM_PROMPT

MESSAGES = [{"role": "user", "content": [{"text": "first"}]},
            {"role": "assistant", "content": [{"text": "not json"}]},
            {"role": "user", "content": [{"text": "try again"}]}]


class StubModels:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def generate_content(self, **request):
        self.calls.append(request)
        if self.error:
            raise self.error
        return self.response


class StubClient:
    def __init__(self, response=None, error=None):
        self.models = StubModels(response, error)


def reply(text="{}", finish=types.FinishReason.STOP, parts=None):
    content = types.Content(role="model", parts=parts if parts is not None else [types.Part(text=text)])
    return types.GenerateContentResponse(candidates=[types.Candidate(content=content, finish_reason=finish)])


def gemini(client, **kwargs):
    return GeminiLLM("gemini-test", client=client, **kwargs)


def api_error(cls, code, status, message="details"):
    return cls(code, {"error": {"code": code, "message": message, "status": status}})


def test_success_sends_json_mode_safety_settings_and_system_prompt():
    client = StubClient(reply('{"summary": "x"}'))
    assert gemini(client).complete(MESSAGES) == '{"summary": "x"}'
    request = client.models.calls[0]
    config = request["config"]
    assert request["model"] == "gemini-test"
    assert config.system_instruction == SYSTEM_PROMPT
    assert config.temperature == 0
    assert config.response_mime_type == "application/json"
    assert {s.category.name for s in config.safety_settings} == {
        "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT"}
    assert config.thinking_config is None


def test_conversation_roles_are_mapped_for_the_retry():
    client = StubClient(reply())
    gemini(client).complete(MESSAGES)
    contents = client.models.calls[0]["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[1]["parts"] == [{"text": "not json"}]


def test_thinking_level_is_optional():
    client = StubClient(reply())
    gemini(client, thinking_level="low").complete(MESSAGES)
    assert client.models.calls[0]["config"].thinking_config.thinking_level.name == "LOW"


def test_thought_parts_are_left_out():
    parts = [types.Part(text="let me think", thought=True), types.Part(text='{"ok": 1}')]
    assert gemini(StubClient(reply(parts=parts))).complete(MESSAGES) == '{"ok": 1}'


def test_blocked_prompt_is_a_guardrail_intervention():
    blocked = types.GenerateContentResponse(
        prompt_feedback=types.GenerateContentResponsePromptFeedback(block_reason=types.BlockedReason.SAFETY))
    with pytest.raises(LLMError) as caught:
        gemini(StubClient(blocked)).complete(MESSAGES)
    assert caught.value.kind == "guardrail_intervened" and caught.value.detail.startswith("input")


@pytest.mark.parametrize("finish, kind", [
    (types.FinishReason.SAFETY, "guardrail_intervened"),
    (types.FinishReason.SPII, "guardrail_intervened"),
    (types.FinishReason.PROHIBITED_CONTENT, "guardrail_intervened"),
    (types.FinishReason.MAX_TOKENS, "truncated"),
    (types.FinishReason.OTHER, "unexpected_finish"),
])
def test_finish_reasons(finish, kind):
    with pytest.raises(LLMError) as caught:
        gemini(StubClient(reply("{", finish))).complete(MESSAGES)
    assert caught.value.kind == kind


def test_empty_replies():
    for response in (types.GenerateContentResponse(candidates=[]), reply(parts=[]), reply("   ")):
        with pytest.raises(LLMError) as caught:
            gemini(StubClient(response)).complete(MESSAGES)
        assert caught.value.kind == "empty_reply"


@pytest.mark.parametrize("error, kind", [
    (api_error(errors.ClientError, 429, "RESOURCE_EXHAUSTED"), "throttled"),
    (api_error(errors.ServerError, 503, "UNAVAILABLE"), "unavailable"),
    (api_error(errors.ServerError, 500, "INTERNAL"), "unavailable"),
    (api_error(errors.ServerError, 504, "DEADLINE_EXCEEDED"), "timeout"),
    (api_error(errors.ClientError, 400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key."),
     "access_denied"),
    (api_error(errors.ClientError, 403, "PERMISSION_DENIED"), "access_denied"),
    (api_error(errors.ClientError, 404, "NOT_FOUND", "models/not-a-model is not found"), "model_not_found"),
    (api_error(errors.ClientError, 400, "FAILED_PRECONDITION", "free tier not available"), "access_denied"),
    (api_error(errors.ClientError, 400, "INVALID_ARGUMENT", "bad field"), "bad_request"),
])
def test_api_errors_become_llm_errors(error, kind):
    with pytest.raises(LLMError) as caught:
        gemini(StubClient(error=error)).complete(MESSAGES)
    assert caught.value.kind == kind


def test_network_timeout_and_connection_errors():
    timeouts, transport = _http_errors()
    assert timeouts, "httpx or httpx2 should be installed with google-genai"
    module = __import__(timeouts[0].__module__.split(".")[0])
    with pytest.raises(LLMError) as caught:
        gemini(StubClient(error=module.ReadTimeout("timed out"))).complete(MESSAGES)
    assert caught.value.kind == "timeout"
    with pytest.raises(LLMError) as caught:
        gemini(StubClient(error=module.ConnectError("no route"))).complete(MESSAGES)
    assert caught.value.kind == "unavailable"


def test_error_kind_without_details():
    assert gemini_error_kind(None, None, None) == "bad_request"


def test_real_client_can_be_built_offline():
    llm = GeminiLLM("gemini-test", api_key="not-a-real-key", timeout_seconds=0.01)
    assert llm.client is not None and llm.model_id == "gemini-test"