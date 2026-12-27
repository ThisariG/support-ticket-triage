from __future__ import annotations

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from app.llm import BedrockLLM, LLMError

MESSAGES = [{"role": "user", "content": [{"text": "hello"}]}]


class StubClient:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.requests = response, error, []

    def converse(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return self.response


def llm(client, guardrail=True):
    return BedrockLLM("model-x", "us-east-1", "gr-123" if guardrail else None, "1" if guardrail else None,
                      client=client)


def test_success_returns_text_and_sends_guardrail():
    client = StubClient({"stopReason": "end_turn", "output": {"message": {"content": [{"text": "{}"}]}}})
    assert llm(client).complete(MESSAGES) == "{}"
    request = client.requests[0]
    assert request["guardrailConfig"]["guardrailIdentifier"] == "gr-123"
    assert request["inferenceConfig"]["temperature"] == 0


@pytest.mark.parametrize("response, kind", [
    ({"stopReason": "guardrail_intervened", "output": {"message": {"content": [{"text": "blocked"}]}}},
     "guardrail_intervened"),
    ({"stopReason": "max_tokens", "output": {"message": {"content": [{"text": "{"}]}}}, "truncated"),
    ({"stopReason": "end_turn", "output": {"message": {"content": []}}}, "empty_reply"),
])
def test_bad_stop_reasons(response, kind):
    with pytest.raises(LLMError) as caught:
        llm(StubClient(response)).complete(MESSAGES)
    assert caught.value.kind == kind


@pytest.mark.parametrize("error, kind", [
    (ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse"), "throttled"),
    (ClientError({"Error": {"Code": "AccessDeniedException"}}, "Converse"), "access_denied"),
    (ReadTimeoutError(endpoint_url="https://bedrock"), "timeout"),
])
def test_errors_become_llm_errors(error, kind):
    with pytest.raises(LLMError) as caught:
        llm(StubClient(error=error)).complete(MESSAGES)
    assert caught.value.kind == kind


def test_no_guardrail_config_when_not_set():
    client = StubClient({"stopReason": "end_turn", "output": {"message": {"content": [{"text": "x"}]}}})
    llm(client, guardrail=False).complete(MESSAGES)
    assert "guardrailConfig" not in client.requests[0]
