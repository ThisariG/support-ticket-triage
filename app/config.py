"""Settings from environment variables (optionally loaded from a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: Path = Path(__file__).resolve().parents[1] / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    region: str
    endpoint_name: str
    bedrock_model_id: str
    guardrail_id: str | None
    guardrail_version: str | None
    confidence_threshold: float
    llm_timeout_seconds: float
    local_model_dir: str

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        env = os.environ.get
        return cls(
            region=env("AWS_REGION", "us-east-1"),
            endpoint_name=env("ENDPOINT_NAME", "ticket-triage"),
            bedrock_model_id=env("BEDROCK_MODEL_ID", ""),
            guardrail_id=env("BEDROCK_GUARDRAIL_ID") or None,
            guardrail_version=env("BEDROCK_GUARDRAIL_VERSION") or None,
            confidence_threshold=float(env("CONFIDENCE_THRESHOLD", "0.6")),
            llm_timeout_seconds=float(env("LLM_TIMEOUT_SECONDS", "15")),
            local_model_dir=env("LOCAL_MODEL_DIR", "build/model"),
        )
