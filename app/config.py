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
    gemini_api_key: str | None
    gemini_model_id: str
    gemini_thinking_level: str | None
    bedrock_model_id: str
    guardrail_id: str | None
    guardrail_version: str | None
    confidence_threshold: float
    llm_timeout_seconds: float
    local_model_dir: str
    use_presidio: bool = False

    def __repr__(self) -> str:   # never print the API key
        return "Settings(region=%r, endpoint=%r, gemini_model=%r, bedrock_model=%r)" % (
            self.region, self.endpoint_name, self.gemini_model_id, self.bedrock_model_id)

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        env = os.environ.get
        return cls(
            region=env("AWS_REGION", "us-east-1"),
            endpoint_name=env("ENDPOINT_NAME", "ticket-triage"),
            gemini_api_key=env("GEMINI_API_KEY") or env("GOOGLE_API_KEY") or None,
            gemini_model_id=env("GEMINI_MODEL_ID", ""),
            gemini_thinking_level=env("GEMINI_THINKING_LEVEL") or None,
            bedrock_model_id=env("BEDROCK_MODEL_ID", ""),
            guardrail_id=env("BEDROCK_GUARDRAIL_ID") or None,
            guardrail_version=env("BEDROCK_GUARDRAIL_VERSION") or None,
            confidence_threshold=float(env("CONFIDENCE_THRESHOLD", "0.6")),
            llm_timeout_seconds=float(env("LLM_TIMEOUT_SECONDS", "15")),
            local_model_dir=env("LOCAL_MODEL_DIR", "build/model"),
            use_presidio=env("PII_USE_PRESIDIO", "false").strip().lower() in ("1", "true", "yes"),
        )