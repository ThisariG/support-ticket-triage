"""The release gate, tested locally with the same code the pipeline runs.

This is the brief's "local test of a model that fails the evaluation criteria":
a deliberately useless model (DummyClassifier) must be rejected, and a real
model must pass.
"""

from __future__ import annotations

import json
import tarfile

import common
import evaluate


def _evaluate(model_dir, data_dir, out_dir):
    evaluate.main(["--model", str(model_dir), "--test", str(data_dir / "test"), "--output", str(out_dir)])
    return json.loads((out_dir / "evaluation.json").read_text())


def test_good_model_passes_gate(good_model_dir, data_dir, tmp_path):
    report = _evaluate(good_model_dir, data_dir, tmp_path)
    decision = common.check_gate(report["metrics"])
    assert decision["passed"], decision["reasons"]


def test_bad_model_is_rejected(bad_model_dir, data_dir, tmp_path):
    report = _evaluate(bad_model_dir, data_dir, tmp_path)
    decision = common.check_gate(report["metrics"])
    assert not decision["passed"]
    assert any("macro F1" in r for r in decision["reasons"])
    assert report["gate_with_default_thresholds"]["passed"] is False


def test_evaluate_reads_sagemaker_tarball(good_model_dir, data_dir, tmp_path):
    """The pipeline hands evaluate.py a model.tar.gz, so test that path too."""
    tar_dir = tmp_path / "model"
    tar_dir.mkdir()
    with tarfile.open(tar_dir / "model.tar.gz", "w:gz") as archive:
        for f in good_model_dir.iterdir():
            archive.add(f, arcname=f.name)
    report = _evaluate(tar_dir, data_dir, tmp_path / "eval")
    assert report["model_version"].startswith("test+")
    for key in (common.METRIC_MACRO_F1, common.METRIC_MIN_CLASS_RECALL, common.METRIC_ACCURACY):
        assert 0.0 <= report["metrics"][key]["value"] <= 1.0


def test_gate_thresholds_are_inclusive():
    metrics = {common.METRIC_MACRO_F1: {"value": common.MIN_MACRO_F1},
               common.METRIC_MIN_CLASS_RECALL: {"value": common.MIN_CLASS_RECALL}}
    assert common.check_gate(metrics)["passed"]


def test_one_weak_queue_fails_gate():
    metrics = {common.METRIC_MACRO_F1: {"value": 0.9}, common.METRIC_MIN_CLASS_RECALL: {"value": 0.1}}
    decision = common.check_gate(metrics)
    assert not decision["passed"] and "per-queue recall" in decision["reasons"][0]
