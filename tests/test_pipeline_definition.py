"""Build the SageMaker pipeline definition offline (AWS mocked with moto).

Skipped unless the dev extras are installed: pip install -r requirements-dev.txt
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("sagemaker")
moto = pytest.importorskip("moto")

import common  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ml"))


@pytest.fixture()
def definition(monkeypatch):
    for key, value in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                       "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(key, value)
    import boto3

    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        import pipeline

        p = pipeline.get_pipeline(region="us-east-1", role_arn="arn:aws:iam::123456789012:role/sm",
                                  bucket="test-bucket", model_package_group="ticket-triage-models")
        return json.loads(p.definition())


def test_steps_in_order(definition):
    assert [s["Name"] for s in definition["Steps"]] == ["SplitData", "TrainModel", "EvaluateModel", "ReleaseGate"]


def test_gate_reads_the_metrics_evaluate_writes(definition):
    gate = definition["Steps"][3]["Arguments"]
    paths = [c["LeftValue"]["Std:JsonGet"]["Path"] for c in gate["Conditions"]]
    assert paths == ["metrics.%s.value" % common.METRIC_MACRO_F1, "metrics.%s.value" % common.METRIC_MIN_CLASS_RECALL]
    assert [s["Type"] for s in gate["IfSteps"]] == ["RegisterModel"]
    assert [s["Type"] for s in gate["ElseSteps"]] == ["Fail"]


def test_candidates_wait_for_human_approval(definition):
    register = definition["Steps"][3]["Arguments"]["IfSteps"][0]["Arguments"]
    assert register["ModelApprovalStatus"] == "PendingManualApproval"


def test_default_thresholds_match_common(definition):
    defaults = {p["Name"]: p.get("DefaultValue") for p in definition["Parameters"]}
    assert defaults["MinMacroF1"] == common.MIN_MACRO_F1
    assert defaults["MinClassRecall"] == common.MIN_CLASS_RECALL
