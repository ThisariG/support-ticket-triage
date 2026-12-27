"""Inference handlers for the SageMaker scikit-learn serving container.

Request  (application/json): {"subject": "...", "body": "..."}  or  {"text": "..."}
Response (application/json): {"queue": "...", "confidence": 0.87,
                              "scores": {...}, "model_version": "..."}
"""

from __future__ import annotations

import json
import os

import joblib

import common

MAX_REQUEST_CHARS = 16000


class _Loaded:
    def __init__(self, model, version):
        self.model = model
        self.version = version


def model_fn(model_dir):
    model = joblib.load(os.path.join(model_dir, common.MODEL_FILE))
    with open(os.path.join(model_dir, common.VERSION_FILE)) as f:
        version = f.read().strip()
    return _Loaded(model, version)


def input_fn(request_body, request_content_type):
    if request_content_type != "application/json":
        raise ValueError("Content-Type must be application/json")
    if isinstance(request_body, (bytes, bytearray)):
        request_body = request_body.decode("utf-8")
    if len(request_body) > MAX_REQUEST_CHARS:
        raise ValueError("request is too large")
    payload = json.loads(request_body)
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    if "text" in payload:
        text = common.build_text("", payload["text"])
    else:
        text = common.build_text(payload.get("subject"), payload.get("body"))
    if len(text) < 5:
        raise ValueError("ticket text is empty")
    return text


def predict_fn(text, loaded):
    probabilities = loaded.model.predict_proba([text])[0]
    classes = [str(c) for c in loaded.model.classes_]
    best = int(probabilities.argmax())
    return {
        "queue": classes[best],
        "confidence": round(float(probabilities[best]), 4),
        "scores": {c: round(float(p), 4) for c, p in zip(classes, probabilities)},
        "model_version": loaded.version,
    }


def output_fn(prediction, accept):
    return json.dumps(prediction)
