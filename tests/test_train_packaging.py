"""When training runs as a processing job, train.py must produce the model.tar.gz
that SageMaker registers and serves, and evaluate.py must be able to read it."""

from __future__ import annotations

import json
import tarfile

import common
import evaluate
import train


def test_package_dir_writes_a_servable_archive(data_dir, tmp_path):
    model_dir, package_dir = tmp_path / "files", tmp_path / "out"
    train.main(["--train", str(data_dir / "train"), "--model-dir", str(model_dir),
                "--package-dir", str(package_dir), "--model-version", "pkg"])
    archive = package_dir / "model.tar.gz"
    with tarfile.open(archive) as tar:
        names = set(tar.getnames())
    assert {common.MODEL_FILE, common.VERSION_FILE, common.LABELS_FILE} <= names   # files at the archive root

    # evaluate.py receives the output folder, exactly as in the pipeline
    evaluate.main(["--model", str(package_dir), "--test", str(data_dir / "test"), "--output", str(tmp_path / "eval")])
    report = json.loads((tmp_path / "eval" / "evaluation.json").read_text())
    assert report["model_version"] == "pkg+local"


def test_job_name_comes_from_processing_config(tmp_path, monkeypatch):
    config = tmp_path / "processingjobconfig.json"
    config.write_text(json.dumps({"ProcessingJobName": "pipelines-abc-TrainModel-xyz"}))
    monkeypatch.delenv("SM_TRAINING_ENV", raising=False)
    monkeypatch.setattr(train, "PROCESSING_CONFIG", str(config))
    assert train.job_name() == "pipelines-abc-TrainModel-xyz"