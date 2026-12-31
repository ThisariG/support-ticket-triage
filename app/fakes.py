"""Stand-ins for the endpoint and the foundation model, for tests and failure demos.

They let you show every failure path on camera without breaking real AWS
resources. Real-dependency failures can be shown too: see docs/runbook.md.
"""

from __future__ import annotations

import json
import re

from app.classifier import ClassifierError
from app.llm import LLMError

LLM_MODES = ["ok", "bad_json", "bad_then_ok", "unsafe", "timeout", "throttled", "guardrail"]
CLASSIFIER_MODES = ["ok", "low_confidence", "down"]


class FakeLLM:
    def __init__(self, mode: str = "ok"):
        if mode not in LLM_MODES:
            raise ValueError("fake LLM mode must be one of %s" % LLM_MODES)
        self.mode, self.calls = mode, 0

    def complete(self, messages: list[dict]) -> str:
        self.calls += 1
        if self.mode in ("timeout", "throttled"):
            raise LLMError(self.mode, "simulated")
        if self.mode == "guardrail":
            raise LLMError("guardrail_intervened", "simulated")
        if self.mode == "bad_json" or (self.mode == "bad_then_ok" and self.calls == 1):
            return "Sure! Here is a summary of the ticket: the customer has a problem."
        ticket = re.search(r"<ticket>\n(.*)\n</ticket>", messages[0]["content"][0]["text"], re.S)
        first = (ticket.group(1) if ticket else "the ticket").split(".")[0][:200]
        brief = {
            "summary": "Customer reports: %s." % first,
            "customer_impact": "medium",
            "next_steps": ["Confirm the details with the customer", "Check recent changes on the account"],
            "handover_note": "Ticket summarised automatically from the redacted text. %s." % first,
        }
        if self.mode == "unsafe":
            brief["handover_note"] = "We will refund the customer in full today. Contact them at jane.doe@example.com."
        return json.dumps(brief)


class FakeClassifier:
    def __init__(self, mode: str = "ok"):
        if mode not in CLASSIFIER_MODES:
            raise ValueError("fake classifier mode must be one of %s" % CLASSIFIER_MODES)
        self.mode = mode

    def predict(self, text: str) -> dict:
        if self.mode == "down":
            raise ClassifierError("EndpointConnectionError: simulated outage")
        confidence = 0.35 if self.mode == "low_confidence" else 0.82
        return {"queue": "Technical Support", "confidence": confidence,
                "scores": {"Technical Support": confidence}, "model_version": "fake"}