"""Clients for the routing model: the deployed endpoint, or a local model folder."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class ClassifierError(Exception):
    pass


class EndpointClassifier:
    """Calls the SageMaker endpoint. boto3 signs every request with SigV4 (IAM auth)."""

    def __init__(self, endpoint_name: str, region: str, timeout_seconds: float = 30, client=None):
        self.endpoint_name = endpoint_name
        # Serverless endpoints can take several seconds on a cold start, hence the longer timeout.
        self.client = client or boto3.client(
            "sagemaker-runtime", region_name=region,
            config=Config(connect_timeout=3, read_timeout=timeout_seconds,
                          retries={"max_attempts": 2, "mode": "standard"}))

    def predict(self, text: str) -> dict:
        try:
            response = self.client.invoke_endpoint(
                EndpointName=self.endpoint_name, ContentType="application/json",
                Accept="application/json", Body=json.dumps({"text": text}))
            return json.loads(response["Body"].read())
        except (ClientError, BotoCoreError, ValueError) as error:
            raise ClassifierError("%s: %s" % (type(error).__name__, error)) from error


class LocalClassifier:
    """Loads a model folder produced by ml/src/train.py, for offline development."""

    def __init__(self, model_dir: str):
        src = Path(__file__).resolve().parents[1] / "ml" / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        import inference  # ml/src/inference.py: the same code the endpoint runs

        self._inference = inference
        try:
            self._loaded = inference.model_fn(model_dir)
        except FileNotFoundError as error:
            raise ClassifierError("no local model at %s (run `make train-local`)" % model_dir) from error

    def predict(self, text: str) -> dict:
        try:
            body = self._inference.input_fn(json.dumps({"text": text}), "application/json")
            return self._inference.predict_fn(body, self._loaded)
        except ValueError as error:
            raise ClassifierError(str(error)) from error
