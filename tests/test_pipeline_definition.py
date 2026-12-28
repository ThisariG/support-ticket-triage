"""Build the SageMaker pipeline definition offline (AWS mocked with moto), in both training modes.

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


def build(monkeypatch, train_with):
    for key, value in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                       "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(key, value)
    import boto3

    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        import pipeline

        p = pipeline.get_pipeline(region="us-east-1", role_arn="arn:aws:iam::123456789012:role/sm",
                                  bucket="test-bucket", model_package_group="ticket-triage-models",
                                  train_with=train_with)
        return json.loads(p.definition())


@pytest.fixture(params=["processing", "training"])
def definition(request, monkeypatch):
    return request.param, build(monkeypatch, request.param)


def steps(definition):
    return {s["Name"]: s for s in definition["Steps"]}


def test_steps_in_order(definition):
    _, d = definition
    assert [s["Name"] for s in d["Steps"]] == ["SplitData", "TrainModel", "EvaluateModel", "ReleaseGate"]


def test_train_step_type_follows_the_switch(definition):
    mode, d = definition
    assert steps(d)["TrainModel"]["Type"] == ("Processing" if mode == "processing" else "Training")


def test_evaluation_reads_the_trained_model(definition):
    _, d = definition
    inputs = steps(d)["EvaluateModel"]["Arguments"]["ProcessingInputs"]
    model_input = next(i for i in inputs if i["S3Input"]["LocalPath"] == "/opt/ml/processing/model")
    assert "TrainModel" in json.dumps(model_input["S3Input"]["S3Uri"])   # data dependency on the train step


def test_processing_mode_packages_and_registers_model_tarball(monkeypatch):
    d = build(monkeypatch, "processing")
    train = steps(d)["TrainModel"]["Arguments"]
    args = json.dumps(train["AppSpecification"]["ContainerArguments"])
    assert "--package-dir" in args and "Parameters.ModelVersion" in args and "Parameters.ModelType" in args
    register = steps(d)["ReleaseGate"]["Arguments"]["IfSteps"][0]["Arguments"]
    model_url = json.dumps(register["InferenceSpecification"]["Containers"][0]["ModelDataUrl"])
    assert "TrainModel" in model_url and "model.tar.gz" in model_url


def test_gate_reads_the_metrics_evaluate_writes(definition):
    _, d = definition
    gate = steps(d)["ReleaseGate"]["Arguments"]
    paths = [c["LeftValue"]["Std:JsonGet"]["Path"] for c in gate["Conditions"]]
    assert paths == ["metrics.%s.value" % common.METRIC_MACRO_F1, "metrics.%s.value" % common.METRIC_MIN_CLASS_RECALL]
    assert [s["Type"] for s in gate["IfSteps"]] == ["RegisterModel"]
    assert [s["Type"] for s in gate["ElseSteps"]] == ["Fail"]


def test_candidates_wait_for_human_approval(definition):
    _, d = definition
    register = steps(d)["ReleaseGate"]["Arguments"]["IfSteps"][0]["Arguments"]
    assert register["ModelApprovalStatus"] == "PendingManualApproval"


def test_default_thresholds_match_common(definition):
    _, d = definition
    defaults = {p["Name"]: p.get("DefaultValue") for p in d["Parameters"]}
    assert defaults["MinMacroF1"] == common.MIN_MACRO_F1
    assert defaults["MinClassRecall"] == common.MIN_CLASS_RECALL