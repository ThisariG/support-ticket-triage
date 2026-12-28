"""Shared settings for the ticket-routing model.

This folder is uploaded to SageMaker and runs inside the built-in scikit-learn
container (framework 1.2-1, Python 3.8+), so keep it free of newer syntax.
The same code is imported by the local tests, which keeps the release gate
that runs in the cloud and the gate that is tested locally identical.
"""

from __future__ import annotations

import re

# ---- Data -------------------------------------------------------------------
TEXT_COLUMN = "text"
LABEL_COLUMN = "label"
LANGUAGE = "en"
TOP_N_QUEUES = 5          # keep the most common queues; merge or drop the rest
MIN_EXAMPLES_PER_QUEUE = 30
MAX_TEXT_CHARS = 4000
RANDOM_SEED = 42
TEST_SIZE = 0.2

# ---- Release gate -----------------------------------------------------------
# PLACEHOLDERS: run a baseline first, then set these and justify them in
# docs/DECISIONS.md. The pipeline uses these as the default parameter values.
MIN_MACRO_F1 = 0.55
MIN_CLASS_RECALL = 0.45

# Keys written to evaluation.json and read by the pipeline's ConditionStep.
METRIC_MACRO_F1 = "macro_f1"
METRIC_MIN_CLASS_RECALL = "min_class_recall"
METRIC_ACCURACY = "accuracy"

MODEL_FILE = "model.joblib"
VERSION_FILE = "model_version.txt"
LABELS_FILE = "labels.txt"


def build_text(subject, body) -> str:
    """Join subject and body the same way at training and inference time."""
    subject = "" if subject is None else str(subject).strip()
    body = "" if body is None else str(body).strip()
    text = (subject + "\n" + body).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:MAX_TEXT_CHARS]


def check_gate(metrics: dict, min_macro_f1: float = MIN_MACRO_F1,
               min_class_recall: float = MIN_CLASS_RECALL) -> dict:
    """Return {"passed": bool, "reasons": [...]} for a metrics dict.

    `metrics` uses the evaluation.json layout: {"macro_f1": {"value": x}, ...}.
    """
    reasons = []
    f1 = float(metrics[METRIC_MACRO_F1]["value"])
    worst = float(metrics[METRIC_MIN_CLASS_RECALL]["value"])
    if f1 < min_macro_f1:
        reasons.append("macro F1 %.3f is below %.3f" % (f1, min_macro_f1))
    if worst < min_class_recall:
        reasons.append("lowest per-queue recall %.3f is below %.3f" % (worst, min_class_recall))
    return {"passed": not reasons, "reasons": reasons}
