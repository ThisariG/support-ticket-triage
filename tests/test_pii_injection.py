"""Fabricated PII added to tickets must be removed before anything leaves the app.

Uses scripts/inject_pii.py on the synthetic sample. Names with no greeting or
sign-off around them ("bare" names) are a known limit of the regex layer: they
are measured and reported, not asserted (Presidio covers them; see scripts/inject_pii.py --presidio).
"""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("faker")

from app import pii  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample" / "tickets_sample.csv"

spec = importlib.util.spec_from_file_location("inject_pii", ROOT / "scripts" / "inject_pii.py")
inject_pii = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inject_pii)


@pytest.fixture(scope="module")
def eval_set():
    return inject_pii.build_eval_set(inject_pii.load_tickets(SAMPLE), count=120, seed=7)


def test_injection_is_repeatable(eval_set):
    again = inject_pii.build_eval_set(inject_pii.load_tickets(SAMPLE), count=120, seed=7)
    assert again == eval_set


def test_injected_values_are_really_in_the_tickets(eval_set):
    for ticket in eval_set:
        for value in ticket["_pii_values"]:
            assert value in ticket["body"]


def test_a_fifth_of_tickets_are_untouched_controls(eval_set):
    controls = [t for t in eval_set if t["_control"]]
    assert len(controls) == 24 and all(not t["_pii_values"] for t in controls)


def test_values_are_clearly_fake(eval_set):
    for ticket in eval_set:
        for item in ticket["_injected"]:
            if item["type"] == "EMAIL":
                assert item["value"].rsplit("@", 1)[1] in {"example.com", "example.net", "example.org"}
            if item["type"] == "PHONE":
                assert "555" in item["value"]
            if item["type"] == "CARD":
                assert item["value"] in inject_pii.TEST_CARDS


def test_every_cued_detail_is_removed(eval_set):
    report = inject_pii.evaluate(eval_set)
    for key, row in report["recall_by_type"].items():
        if "(cued)" in key:
            assert row["recall"] == 1.0, (key, report["missed_values"])
    assert "NAME (bare)" in report["recall_by_type"]   # measured, not asserted


def test_untouched_tickets_are_left_alone(eval_set):
    assert inject_pii.evaluate(eval_set)["redactions_on_untouched_tickets"] == {}


def test_no_false_alarms_on_clean_sample_data():
    """Guards against over-redaction, e.g. 'Best wishes' being treated as a name."""
    with SAMPLE.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            assert pii.redact(row["subject"] + "\n" + row["body"]).counts == {}, row["body"]