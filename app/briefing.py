"""Turn a (redacted) ticket into a validated, safe handover brief, or fall back.

Order of checks:
  input check (prompt injection) -> circuit breaker -> model call
  -> JSON + schema validation (one retry) -> local safety checks -> result
Any failure returns a clearly marked fallback brief, so routing never stops
just because the foundation model is down or misbehaving.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from pydantic import ValidationError

from app import pii, safety
from app.llm import LLMError
from app.prompts import RETRY_TEMPLATE, USER_TEMPLATE
from app.schemas import TicketBrief


class CircuitBreaker:
    """After `threshold` failures in a row, skip the model for `cooldown` seconds."""

    def __init__(self, threshold: int = 3, cooldown_seconds: float = 60, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown_seconds, clock
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "open" if self.clock() - self.opened_at < self.cooldown else "half-open"

    def allow(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        self.failures, self.opened_at = 0, None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


@dataclass
class BriefResult:
    status: str                       # "ok" or "fallback"
    brief: dict
    reason: str | None = None
    attempts: int = 0
    redacted_counts: dict = field(default_factory=dict)


def parse_brief(raw: str) -> TicketBrief:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    return TicketBrief.model_validate(json.loads(text[start:end + 1]))


def fallback_brief(redacted_ticket: str, reason: str) -> dict:
    return {
        "summary": "Automatic summary unavailable (%s). Read the ticket text below." % reason,
        "customer_impact": "unknown",
        "next_steps": ["Read the original ticket", "Confirm the queue and priority manually"],
        "handover_note": redacted_ticket[:600],
        "needs_human_review": True,
    }


class Briefer:
    def __init__(self, llm, breaker: CircuitBreaker | None = None, max_attempts: int = 2):
        self.llm = llm
        self.breaker = breaker or CircuitBreaker()
        self.max_attempts = max_attempts

    def brief(self, redaction: pii.Redaction, queue: str) -> BriefResult:
        def fallback(reason: str, attempts: int) -> BriefResult:
            return BriefResult("fallback", fallback_brief(redaction.text, reason), reason, attempts,
                               dict(redaction.counts))

        input_problems = safety.check_input(redaction.text)
        if input_problems:   # a content problem: never sent, and does not count against the breaker
            return fallback("input blocked: %s" % "; ".join(input_problems), 0)
        if not self.breaker.allow():
            return fallback("model temporarily disabled after repeated failures", 0)

        messages = [{"role": "user", "content": [{"text": USER_TEMPLATE.format(queue=queue, ticket=redaction.text)}]}]
        for attempt in range(1, self.max_attempts + 1):
            try:
                raw = self.llm.complete(messages)
            except LLMError as error:
                if error.kind == "guardrail_intervened":   # content problem, not a dependency problem
                    return fallback("blocked by the model's safety filter: %s" % (error.detail or "unknown"),
                                    attempt)
                self.breaker.record_failure()
                return fallback("model call failed: %s" % error.kind, attempt)
            self.breaker.record_success()

            try:
                brief = parse_brief(raw)
            except (ValueError, ValidationError) as error:
                short = str(error).splitlines()[0][:200]
                messages += [{"role": "assistant", "content": [{"text": raw[:2000]}]},
                             {"role": "user", "content": [{"text": RETRY_TEMPLATE.format(error=short)}]}]
                continue

            problems = safety.check_output(brief, redaction)
            if problems:
                return fallback("output blocked: %s" % "; ".join(problems), attempt)
            return BriefResult("ok", {**brief.model_dump(), "needs_human_review": False}, None, attempt,
                               dict(redaction.counts))

        return fallback("model reply failed validation %d times" % self.max_attempts, self.max_attempts)