from __future__ import annotations

from app.briefing import Briefer
from app.classifier import LocalClassifier
from app.fakes import FakeClassifier, FakeLLM
from app.triage import TriageService


def service(classifier, llm_mode="ok"):
    return TriageService(classifier, Briefer(FakeLLM(llm_mode)), confidence_threshold=0.6)


def test_end_to_end_with_local_model(good_model_dir, pii_tickets):
    out = service(LocalClassifier(str(good_model_dir))).handle(pii_tickets[0])
    assert out["status"] == "processed" and out["brief_status"] == "ok"
    assert out["route"]["queue"] == "Billing and Payments"
    assert out["pii_redacted"]["EMAIL"] == 1


def test_classifier_outage_still_produces_brief(pii_tickets):
    out = service(FakeClassifier("down")).handle(pii_tickets[1])
    assert out["route"]["decision"] == "manual_review" and "unavailable" in out["route"]["reason"]
    assert out["brief_status"] == "ok"


def test_low_confidence_goes_to_manual_review(pii_tickets):
    out = service(FakeClassifier("low_confidence")).handle(pii_tickets[0])
    assert out["route"]["decision"] == "manual_review"


def test_both_dependencies_down(pii_tickets):
    out = service(FakeClassifier("down"), "timeout").handle(pii_tickets[0])
    assert out["route"]["decision"] == "manual_review" and out["brief_status"] == "fallback"


def test_bad_input_is_rejected(pii_tickets):
    out = service(FakeClassifier("ok")).handle(pii_tickets[3])
    assert out["status"] == "rejected_input"
