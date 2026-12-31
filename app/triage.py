"""The ticket workflow: validate -> redact -> route (ML) -> brief (FM) -> result.

    python -m app.triage tests/fixtures/tickets_with_pii.json --classifier local --llm fake:ok
    python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm gemini
    python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:down --llm fake:timeout

--classifier: endpoint | local | fake:ok | fake:low_confidence | fake:down
--llm:        gemini | bedrock | fake:ok | fake:bad_json | fake:bad_then_ok | fake:unsafe |
              fake:timeout | fake:throttled | fake:guardrail
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app import pii
from app.briefing import Briefer, CircuitBreaker
from app.classifier import ClassifierError, EndpointClassifier, LocalClassifier
from app.config import Settings
from app.fakes import FakeClassifier, FakeLLM
from app.llm import BedrockLLM, GeminiLLM
from app.schemas import TicketIn


class TriageService:
    def __init__(self, classifier, briefer: Briefer, confidence_threshold: float = 0.6,
                 show_redacted: bool = False, use_presidio: bool = False):
        self.classifier = classifier
        self.briefer = briefer
        self.confidence_threshold = confidence_threshold
        self.show_redacted = show_redacted   # add the redacted text and where it went (for evidence)
        self.use_presidio = use_presidio     # second redaction layer for names (PII_USE_PRESIDIO=true)

    def handle(self, raw_ticket: dict) -> dict:
        try:
            ticket = TicketIn.model_validate(raw_ticket)
        except ValidationError as error:
            return {"ticket_id": str(raw_ticket.get("ticket_id", "unknown")), "status": "rejected_input",
                    "errors": [e["msg"] for e in error.errors()]}

        # Redact once, first. Everything downstream (our endpoint included) sees placeholders only.
        redaction = pii.redact((ticket.subject + "\n" + ticket.body).strip(), use_presidio=self.use_presidio)

        try:
            prediction = self.classifier.predict(redaction.text)
            confident = prediction["confidence"] >= self.confidence_threshold
            route = {
                "queue": prediction["queue"],
                "confidence": prediction["confidence"],
                "model_version": prediction.get("model_version"),
                "decision": "auto_route" if confident else "manual_review",
                "reason": None if confident else "confidence below %.2f" % self.confidence_threshold,
            }
        except ClassifierError as error:
            route = {"queue": None, "confidence": None, "model_version": None,
                     "decision": "manual_review", "reason": "classifier unavailable: %s" % error}

        result = self.briefer.brief(redaction, route["queue"] or "not yet routed")
        output = {
            "ticket_id": ticket.ticket_id,
            "status": "processed",
            "route": route,
            "brief_status": result.status,
            "brief_fallback_reason": result.reason,
            "model_attempts": result.attempts,   # 2 means the first reply was invalid and was retried
            "brief": result.brief,
            "pii_redacted": result.redacted_counts,
            "breaker_state": self.briefer.breaker.state,
        }
        if self.show_redacted:
            output["redacted_text"] = redaction.text
            # The endpoint is always given the redacted text; the foundation model only if it was called.
            output["sent_to"] = ["routing endpoint"] + (["foundation model"] if result.attempts > 0 else [])
        return output


def build_service(classifier_opt: str, llm_opt: str, settings: Settings, show_redacted: bool = False) -> TriageService:
    if classifier_opt == "endpoint":
        classifier = EndpointClassifier(settings.endpoint_name, settings.region)
    elif classifier_opt == "local":
        classifier = LocalClassifier(settings.local_model_dir)
    elif classifier_opt.startswith("fake:"):
        classifier = FakeClassifier(classifier_opt.split(":", 1)[1])
    else:
        raise SystemExit("unknown --classifier %r" % classifier_opt)

    if llm_opt == "gemini":
        if not settings.gemini_api_key:
            raise SystemExit("Set GEMINI_API_KEY in .env (see .env.example). Never commit it.")
        if not settings.gemini_model_id:
            raise SystemExit("Set GEMINI_MODEL_ID in .env (see .env.example)")
        llm = GeminiLLM(settings.gemini_model_id, settings.gemini_api_key, settings.llm_timeout_seconds,
                        thinking_level=settings.gemini_thinking_level)
    elif llm_opt == "bedrock":
        if not settings.bedrock_model_id:
            raise SystemExit("Set BEDROCK_MODEL_ID (see .env.example)")
        if not settings.guardrail_id:
            print("WARNING: no BEDROCK_GUARDRAIL_ID set; running without the Bedrock guardrail", file=sys.stderr)
        llm = BedrockLLM(settings.bedrock_model_id, settings.region, settings.guardrail_id,
                         settings.guardrail_version, settings.llm_timeout_seconds)
    elif llm_opt.startswith("fake:"):
        llm = FakeLLM(llm_opt.split(":", 1)[1])
    else:
        raise SystemExit("unknown --llm %r" % llm_opt)
    if settings.use_presidio and not pii.presidio_available():
        raise SystemExit("PII_USE_PRESIDIO is on but Presidio isn't installed: "
                         "pip install presidio-analyzer && python -m spacy download en_core_web_lg")
    return TriageService(classifier, Briefer(llm, CircuitBreaker()), settings.confidence_threshold,
                         show_redacted=show_redacted, use_presidio=settings.use_presidio)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tickets", help="JSON file with one ticket or a list of tickets")
    parser.add_argument("--classifier", default="local")
    parser.add_argument("--llm", default="fake:ok")
    parser.add_argument("--show-redacted", action="store_true",
                        help="also print the redacted text and which services received it")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.tickets).read_text(encoding="utf-8"))
    tickets = data if isinstance(data, list) else [data]
    service = build_service(args.classifier, args.llm, Settings.from_env(), show_redacted=args.show_redacted)
    for raw in tickets:
        print(json.dumps(service.handle(raw), indent=2))


if __name__ == "__main__":
    main()