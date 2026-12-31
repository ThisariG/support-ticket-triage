"""Find and replace personal data before any text leaves the application.

Every value is swapped for a placeholder such as [EMAIL_1]. The mapping stays
in memory on our side and is never sent to the foundation model.

Layers (defence in depth):
  1. regex detectors below (fast, predictable, unit-tested)
  2. optional Microsoft Presidio for names and places (`pip install presidio-analyzer`)
  3. checks on the model's reply (app/safety.py), plus the provider's own filter
     where there is one (the optional Bedrock guardrail in infra/guardrail.yaml
     masks personal data; a Gemini reply stopped for personal data is rejected)
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field

NAME_STOPWORDS = {
    "best", "kind", "regards", "team", "support", "customer", "service", "thanks", "thank",
    "hello", "hi", "dear", "sir", "madam", "all", "everyone", "there", "the", "a", "an",
    "sincerely", "cheers", "warm", "many", "and", "your", "you", "for", "help",
}


@dataclass
class Span:
    kind: str
    start: int
    end: int
    value: str


@dataclass
class Redaction:
    text: str
    entities: dict = field(default_factory=dict)   # placeholder -> original value (kept locally)
    counts: dict = field(default_factory=dict)     # kind -> how many values were replaced


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
ACCOUNT = re.compile(r"\b(?:ACC|ACCT|CUST|CID|ORD)[-_#]?\d{4,}\b", re.IGNORECASE)
ACCOUNT_PHRASE = re.compile(
    r"\b(?:account|customer|member|order|policy)\s*(?:id|no\.?|number|#)\s*(?:is\s+)?[:#]?\s*([A-Z0-9][A-Z0-9-]{4,})",
    re.IGNORECASE)
IP = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
PHONE = re.compile(r"(?<![\w+(])(?:\+|\()?\d[\d\s().-]{7,18}\d(?!\w)")
# A name is 1-3 capitalised words (O'Neil and Smith-Jones allowed) on the same line.
# Only the cue words ignore case; the name itself must be capitalised, so ordinary
# words after a cue ("Best wishes", "thanks for your help") are not taken as names.
_CUE_WORD = r"(?!(?i:regards|thanks|thank|sincerely|cheers|best|kind|warm|many|hello|hi|dear)\b)"
_NAME = _CUE_WORD + r"[A-Z][a-zA-Z'\u2019-]+(?:[ \t]+[A-Z][a-zA-Z'\u2019-]+){0,2}"
NAME_INTRO = re.compile(r"\b(?i:my name is|this is|i am|i'm)\s+(" + _NAME + r")")
NAME_SIGNOFF = re.compile(
    r"\b(?i:regards|thanks|thank you|sincerely|cheers|best)[ \t]*[,.!-]?[ \t]*\n?[ \t]*(" + _NAME + r")")


def _regex_spans(text: str, include_names: bool = True) -> list[Span]:
    spans: list[Span] = []
    for m in EMAIL.finditer(text):
        spans.append(Span("EMAIL", m.start(), m.end(), m.group()))
    for m in CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            spans.append(Span("CARD", m.start(), m.end(), m.group()))
    for m in ACCOUNT.finditer(text):
        spans.append(Span("ACCOUNT_ID", m.start(), m.end(), m.group()))
    for m in ACCOUNT_PHRASE.finditer(text):
        if any(ch.isdigit() for ch in m.group(1)):
            spans.append(Span("ACCOUNT_ID", m.start(1), m.end(1), m.group(1)))
    for m in IP.finditer(text):
        spans.append(Span("IP_ADDRESS", m.start(), m.end(), m.group()))
    for m in PHONE.finditer(text):
        if 9 <= len(re.sub(r"\D", "", m.group())) <= 15:
            spans.append(Span("PHONE", m.start(), m.end(), m.group()))
    if include_names:
        for pattern in (NAME_INTRO, NAME_SIGNOFF):
            for m in pattern.finditer(text):
                words = m.group(1).split()
                while words and words[-1].lower() in NAME_STOPWORDS:
                    words.pop()
                if words and words[0].lower() not in NAME_STOPWORDS:
                    value = " ".join(words)
                    spans.append(Span("NAME", m.start(1), m.start(1) + len(value), value))
    return spans


@functools.lru_cache(maxsize=1)
def _presidio_engine():
    """Load Presidio once (it loads a spaCy model). None if it is not installed."""
    try:
        from presidio_analyzer import AnalyzerEngine
    except ImportError:
        return None
    return AnalyzerEngine()


def presidio_available() -> bool:
    return _presidio_engine() is not None


def _presidio_spans(text: str) -> list[Span]:
    engine = _presidio_engine()
    if engine is None:
        return []
    results = engine.analyze(text=text, language="en", entities=["PERSON", "LOCATION"])
    kinds = {"PERSON": "NAME", "LOCATION": "LOCATION"}
    return [Span(kinds[r.entity_type], r.start, r.end, text[r.start:r.end]) for r in results if r.score >= 0.6]


def _resolve_overlaps(spans: list[Span]) -> list[Span]:
    chosen: list[Span] = []
    for span in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if chosen and span.start < chosen[-1].end:
            continue  # overlaps a longer/earlier span that already covers it
        chosen.append(span)
    return chosen


def find_pii(text: str, include_names: bool = True, use_presidio: bool = False) -> list[Span]:
    spans = _regex_spans(text, include_names)
    if use_presidio:
        spans += _presidio_spans(text)
    return _resolve_overlaps(spans)


def redact(text: str, use_presidio: bool = False) -> Redaction:
    result = Redaction(text=text)
    by_value: dict = {}
    pieces, last = [], 0
    for span in find_pii(text, use_presidio=use_presidio):
        key = (span.kind, span.value.lower())
        if key not in by_value:
            result.counts[span.kind] = result.counts.get(span.kind, 0) + 1
            placeholder = "[%s_%d]" % (span.kind, result.counts[span.kind])
            by_value[key] = placeholder
            result.entities[placeholder] = span.value
        pieces.append(text[last:span.start])
        pieces.append(by_value[key])
        last = span.end
    pieces.append(text[last:])
    result.text = "".join(pieces)
    return result