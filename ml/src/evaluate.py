"""Score a trained model on the held-out test set and write evaluation.json.

Runs as the pipeline's evaluation Processing step. The pipeline's
ConditionStep reads metrics.<name>.value from the file this script writes.
Locally `--model` can be a model.tar.gz or a folder:

    python ml/src/evaluate.py --model build/model --test build/data/test --output build/eval
"""

from __future__ import annotations

import argparse
import io
import json
import os
import tarfile

import joblib
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

import common


def load_model(path: str):
    """Return (model, version) from a folder or a SageMaker model.tar.gz."""
    if os.path.isdir(path):
        tar_path = os.path.join(path, "model.tar.gz")
        if not os.path.exists(tar_path):
            model = joblib.load(os.path.join(path, common.MODEL_FILE))
            with open(os.path.join(path, common.VERSION_FILE)) as f:
                return model, f.read().strip()
        path = tar_path
    wanted = {common.MODEL_FILE: None, common.VERSION_FILE: None}
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            name = member.name[2:] if member.name.startswith("./") else member.name
            if member.isfile() and name in wanted:
                wanted[name] = archive.extractfile(member).read()
    if None in wanted.values():
        raise SystemExit("model archive is missing %s" % [k for k, v in wanted.items() if v is None])
    model = joblib.load(io.BytesIO(wanted[common.MODEL_FILE]))
    return model, wanted[common.VERSION_FILE].decode().strip()


def compute_metrics(model, texts, labels) -> dict:
    predictions = model.predict(texts)
    report = classification_report(labels, predictions, output_dict=True, zero_division=0)
    classes = sorted(set(labels))
    per_class_recall = {c: float(report[c]["recall"]) for c in classes}
    return {
        "metrics": {
            common.METRIC_MACRO_F1: {"value": float(f1_score(labels, predictions, average="macro", zero_division=0))},
            common.METRIC_MIN_CLASS_RECALL: {"value": min(per_class_recall.values())},
            common.METRIC_ACCURACY: {"value": float(accuracy_score(labels, predictions))},
        },
        "per_class_recall": per_class_recall,
        "confusion_matrix": {
            "labels": classes,
            "matrix": confusion_matrix(labels, predictions, labels=classes).tolist(),
        },
        "test_rows": len(labels),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="/opt/ml/processing/model")
    parser.add_argument("--test", default="/opt/ml/processing/test")
    parser.add_argument("--output", default="/opt/ml/processing/evaluation")
    args = parser.parse_args(argv)

    model, version = load_model(args.model)
    test = pd.read_csv(os.path.join(args.test, "test.csv"))
    result = compute_metrics(model, test[common.TEXT_COLUMN].astype(str).tolist(),
                             test[common.LABEL_COLUMN].astype(str).tolist())
    result["model_version"] = version
    # Informational copy of the gate decision. The pipeline's ConditionStep makes
    # the real decision using its own parameters (same defaults as common.py).
    result["gate_with_default_thresholds"] = common.check_gate(result["metrics"])

    os.makedirs(args.output, exist_ok=True)
    with open(os.path.join(args.output, "evaluation.json"), "w") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
