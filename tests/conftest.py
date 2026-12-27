"""Shared fixtures: a tiny model trained on the synthetic sample, built once per test run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import split
import train

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "data" / "sample"
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("data")
    split.main(["--input", str(SAMPLE_DIR), "--output", str(out)])
    return out


@pytest.fixture(scope="session")
def good_model_dir(data_dir, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("model_good")
    train.main(["--train", str(data_dir / "train"), "--model-dir", str(out), "--model-version", "test"])
    return out


@pytest.fixture(scope="session")
def bad_model_dir(data_dir, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("model_bad")
    train.main(["--train", str(data_dir / "train"), "--model-dir", str(out), "--model-type", "dummy"])
    return out


@pytest.fixture()
def pii_tickets() -> list[dict]:
    return json.loads((FIXTURES / "tickets_with_pii.json").read_text())
