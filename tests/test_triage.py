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


def test_prompt_injection_ticket_goes_to_a_person(pii_tickets):
    out = service(FakeClassifier("ok")).handle(pii_tickets[2])
    assert out["brief_status"] == "fallback" and "prompt injection" in out["brief_fallback_reason"]
    assert out["route"]["decision"] == "auto_route"          # routing still works


def test_gemini_needs_a_key_and_model(monkeypatch):
    import pytest
    from app.config import Settings
    from app.triage import build_service

    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL_ID"):
        monkeypatch.setenv(name, "")
    settings = Settings.from_env()
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        build_service("fake:ok", "gemini", settings)
    settings.gemini_api_key = "secret-value"
    with pytest.raises(SystemExit, match="GEMINI_MODEL_ID"):
        build_service("fake:ok", "gemini", settings)
    assert "secret-value" not in repr(settings)


def test_breaker_demo_file_opens_the_breaker():
    import json
    from pathlib import Path

    tickets = json.loads((Path(__file__).parent / "fixtures" / "breaker_demo_tickets.json").read_text())
    llm = FakeLLM("timeout")
    svc = TriageService(FakeClassifier("ok"), Briefer(llm), confidence_threshold=0.6)
    outputs = [svc.handle(t) for t in tickets]
    assert [o["breaker_state"] for o in outputs] == ["closed", "closed", "open", "open", "open"]
    assert "temporarily disabled" in outputs[3]["brief_fallback_reason"] and llm.calls == 3
    assert all(o["route"]["decision"] == "auto_route" for o in outputs)   # routing unaffected


def test_show_redacted_says_where_the_text_went(pii_tickets):
    svc = TriageService(FakeClassifier("ok"), Briefer(FakeLLM("ok")), confidence_threshold=0.6, show_redacted=True)
    sent, injected, rejected = (svc.handle(pii_tickets[i]) for i in (0, 2, 3))
    assert sent["sent_to"] == ["routing endpoint", "foundation model"]
    assert "[EMAIL_1]" in sent["redacted_text"] and "@" not in sent["redacted_text"]
    assert injected["sent_to"] == ["routing endpoint"]           # held back from the model
    assert "redacted_text" not in rejected and "sent_to" not in rejected
    plain = service(FakeClassifier("ok")).handle(pii_tickets[0])
    assert "redacted_text" not in plain


def test_output_shows_the_retry(pii_tickets):
    out = service(FakeClassifier("ok"), "bad_then_ok").handle(pii_tickets[0])
    assert out["brief_status"] == "ok" and out["model_attempts"] == 2
    assert service(FakeClassifier("ok")).handle(pii_tickets[2])["model_attempts"] == 0   # injection: never called


def test_presidio_layer_is_used_when_switched_on(monkeypatch):
    from app import pii

    def fake_presidio(text):
        start = text.index("Edwin Burns")
        return [pii.Span("NAME", start, start + len("Edwin Burns"), "Edwin Burns")]

    monkeypatch.setattr(pii, "_presidio_spans", fake_presidio)
    ticket = {"ticket_id": "P-1", "subject": "Refund status",
              "body": "Edwin Burns from our finance team asked me to follow up on this refund."}
    on = TriageService(FakeClassifier("ok"), Briefer(FakeLLM("ok")), use_presidio=True, show_redacted=True)
    off = TriageService(FakeClassifier("ok"), Briefer(FakeLLM("ok")), show_redacted=True)
    assert "Edwin Burns" not in on.handle(ticket)["redacted_text"]
    assert "Edwin Burns" in off.handle(ticket)["redacted_text"]          # regex alone misses bare names


def test_presidio_switch_fails_loudly_when_not_installed(monkeypatch):
    import pytest
    from app import pii
    from app.config import Settings
    from app.triage import build_service

    monkeypatch.setattr(pii, "presidio_available", lambda: False)
    monkeypatch.setenv("PII_USE_PRESIDIO", "true")
    with pytest.raises(SystemExit, match="Presidio"):
        build_service("fake:ok", "fake:ok", Settings.from_env())