"""Show the release gate rejecting a bad model, locally (for the demo video / evidence).

Runs the same split, train and evaluate code the pipeline runs, twice:
a real model and a deliberately useless one (DummyClassifier).

    python scripts/local_gate_demo.py                       # synthetic sample data
    python scripts/local_gate_demo.py --input data/raw      # the real dataset
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml" / "src"))

import common  # noqa: E402
import evaluate  # noqa: E402
import split  # noqa: E402
import train  # noqa: E402


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=str(ROOT / "data" / "sample"))
    parser.add_argument("--work", default=str(ROOT / "build" / "gate-demo"))
    args = parser.parse_args()
    work = Path(args.work)

    quiet(split.main, ["--input", args.input, "--output", str(work / "data")])
    print("Release gate: macro F1 >= %.2f AND lowest per-queue recall >= %.2f\n"
          % (common.MIN_MACRO_F1, common.MIN_CLASS_RECALL))

    failed = False
    for model_type in ("logreg", "dummy"):
        model_dir = work / ("model-" + model_type)
        quiet(train.main, ["--train", str(work / "data" / "train"), "--model-dir", str(model_dir),
                           "--model-type", model_type, "--model-version", "local-" + model_type])
        report = quiet(evaluate.main, ["--model", str(model_dir), "--test", str(work / "data" / "test"),
                                       "--output", str(work / ("eval-" + model_type))])
        decision = common.check_gate(report["metrics"])
        metrics = {k: round(v["value"], 3) for k, v in report["metrics"].items()}
        verdict = "REGISTER (pending approval)" if decision["passed"] else "REJECT (nothing registered)"
        print("%-7s %s\n        -> %s" % (model_type, json.dumps(metrics), verdict))
        for reason in decision["reasons"]:
            print("           - " + reason)
        failed = failed or (model_type == "dummy" and decision["passed"])
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
