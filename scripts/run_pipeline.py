"""Create or update the SageMaker pipeline and start a run.

Used by .github/workflows/train.yml, and runnable from your laptop:

    python scripts/run_pipeline.py --wait
    python scripts/run_pipeline.py --model-type dummy --wait   # forced gate failure, for evidence

Settings come from flags or environment variables (see .env.example).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "nogit"


def main() -> None:
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=env("AWS_REGION", "us-east-1"))
    parser.add_argument("--role-arn", default=env("SM_EXECUTION_ROLE_ARN"))
    parser.add_argument("--bucket", default=env("ARTIFACT_BUCKET"))
    parser.add_argument("--model-package-group", default=env("MODEL_PACKAGE_GROUP", "ticket-triage-models"))
    parser.add_argument("--pipeline-name", default=env("PIPELINE_NAME", "ticket-triage-pipeline"))
    parser.add_argument("--input-data", default=env("TRAINING_DATA_S3"),
                        help="S3 prefix holding the raw CSV (default s3://<bucket>/data/raw/)")
    parser.add_argument("--model-version", default=env("MODEL_VERSION") or git_sha())
    parser.add_argument("--model-type", default="logreg", choices=["logreg", "dummy"])
    parser.add_argument("--min-macro-f1", type=float)
    parser.add_argument("--min-class-recall", type=float)
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    if not args.role_arn or not args.bucket:
        parser.error("set --role-arn/SM_EXECUTION_ROLE_ARN and --bucket/ARTIFACT_BUCKET")

    from pipeline import get_pipeline

    pipeline = get_pipeline(region=args.region, role_arn=args.role_arn, bucket=args.bucket,
                            model_package_group=args.model_package_group,
                            pipeline_name=args.pipeline_name)
    pipeline.upsert(role_arn=args.role_arn, description="Ticket routing: split, train, evaluate, gate, register")

    parameters = {"ModelVersion": args.model_version, "ModelType": args.model_type}
    if args.input_data:
        parameters["InputDataUrl"] = args.input_data
    if args.min_macro_f1 is not None:
        parameters["MinMacroF1"] = args.min_macro_f1
    if args.min_class_recall is not None:
        parameters["MinClassRecall"] = args.min_class_recall

    execution = pipeline.start(parameters=parameters,
                               execution_display_name="v-%s-%s" % (args.model_version, args.model_type))
    print("Started:", execution.arn)
    print("Parameters:", json.dumps(parameters))
    if args.wait:
        from botocore.exceptions import WaiterError

        try:
            execution.wait(delay=30, max_attempts=120)
        except WaiterError:
            pass  # a failed run (for example a rejected candidate) is reported below
        for step in reversed(execution.list_steps()):
            print("%-34s %-10s %s" % (step["StepName"], step["StepStatus"], step.get("FailureReason", "")))
        status = execution.describe()["PipelineExecutionStatus"]
        print("Pipeline finished:", status)
        sys.exit(0 if status == "Succeeded" else 1)


if __name__ == "__main__":
    main()
