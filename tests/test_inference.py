from __future__ import annotations

import json

import pytest

import inference


def test_prediction_shape(good_model_dir):
    loaded = inference.model_fn(str(good_model_dir))
    text = inference.input_fn(json.dumps({"subject": "Service is down", "body": "Nobody can log in"}),
                              "application/json")
    result = inference.predict_fn(text, loaded)
    assert set(result) == {"queue", "confidence", "scores", "model_version"}
    assert 0 <= result["confidence"] <= 1
    assert result["queue"] in result["scores"]
    assert json.loads(inference.output_fn(result, "application/json")) == result


@pytest.mark.parametrize("body, content_type", [
    ('{"text": "hi"}', "application/json"),          # too short
    ('["not", "an", "object"]', "application/json"),
    ('{"text": "printer is broken again"}', "text/plain"),
])
def test_bad_requests_are_rejected(body, content_type):
    with pytest.raises(ValueError):
        inference.input_fn(body, content_type)
