"""Checks run on the model's output before anyone sees it.

The Bedrock guardrail screens content categories (hate, violence, prompt
attacks...) and personal data. These local checks cover rules specific to
this workflow that a generic guardrail does not know about.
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
