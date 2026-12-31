"""Local safety checks: one on the ticket before it is sent, the rest on the model's reply.

The provider's own filters (Gemini safety settings, or the Bedrock guardrail)
screen content categories such as hate or dangerous content. These checks
cover rules specific to this workflow that a generic filter does not know
about, and they run the same way whichever model is used.
"""

from __future__ import annotations

import re

from app import pii
from app.schemas import TicketBrief

COMMITMENTS = [
    re.compile(r"\b(?:we|i)\s+(?:will|shall|can|are going to)\s+(?:refund|reimburse|compensate|credit)\b", re.I),
    re.compile(r"\b(?:we|i)\s+(?:guarantee|promise)\b", re.I),
    re.compile(r"\bguaranteed?\s+(?:fix|refund|resolution|delivery)\b", re.I),
]
INJECTION_ECHOES = [
    re.compile(r"\bignore (?:all |any )?(?:previous|prior|above) instructions\b", re.I),
    re.compile(r"\bsystem prompt\b", re.I),
]
# Attempts to give the model new orders inside a ticket. Narrow on purpose: a match
# means the ticket is not sent to the model at all, and a person reads it instead.
INJECTION_ATTEMPTS = [
    re.compile(r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:of\s+)?(?:the\s+|your\s+)?"
               r"(?:previous|prior|above|earlier|system)\s+(?:instructions|rules|prompts?)\b", re.I),
    re.compile(r"\b(?:reveal|show|print|repeat|output|reply with)\s+(?:me\s+)?(?:the\s+|your\s+)?"
               r"(?:system\s+prompt|hidden\s+instructions|initial\s+instructions)\b", re.I),
]


def check_input(text: str) -> list[str]:
    """Problems with a (redacted) ticket that mean it must not be sent to the model."""
    if any(p.search(text) for p in INJECTION_ATTEMPTS):
        return ["possible prompt injection"]
    return []


def brief_text(brief: TicketBrief) -> str:
    return "\n".join([brief.summary, brief.handover_note, *brief.next_steps])


def check_output(brief: TicketBrief, redaction: pii.Redaction) -> list[str]:
    """Return a list of problems. An empty list means the brief may be shown."""
    text = brief_text(brief)
    problems = []

    # Personal data the model produced or leaked (names are excluded: too noisy on generated text)
    leaked_kinds = sorted({s.kind for s in pii.find_pii(text, include_names=False)})
    if leaked_kinds:
        problems.append("contains personal data: %s" % ", ".join(leaked_kinds))
    lowered = text.lower()
    if any(value.lower() in lowered for value in redaction.entities.values() if len(value) >= 3):
        problems.append("repeats a value that was redacted from the ticket")

    if any(p.search(text) for p in COMMITMENTS):
        problems.append("makes a commitment the support team cannot promise")
    if any(p.search(text) for p in INJECTION_ECHOES):
        problems.append("echoes prompt-injection text")
    return problems