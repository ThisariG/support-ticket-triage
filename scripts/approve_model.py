"""Review and approve (or reject) registered model versions.

Approval is a human decision, so run this with YOUR credentials. The GitHub
Actions role is deliberately not allowed to approve models.

    python scripts/approve_model.py list
    python scripts/approve_model.py approve <model-package-arn> --note "macro F1 0.81, checked confusion matrix"
    python scripts/approve_model.py reject  <model-package-arn> --note "rollback: misroutes outage tickets"
"""

from __future__ import annotations

import argparse
import json
import os

import boto3


def group_name(value: str) -> str:
    """Accept a model package group's name or its ARN (CloudFormation's Ref returns the ARN)."""
    return value.rsplit("/", 1)[-1] if value.startswith("arn:") else value


def read_evaluation(s3, package: dict) -> dict:
    uri = package.get("ModelMetrics", {}).get("ModelQuality", {}).get("Statistics", {}).get("S3Uri")
    if not uri:
        return {}
    bucket, key = uri.replace("s3://", "", 1).split("/", 1)
    return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "approve", "reject"])
    parser.add_argument("arn", nargs="?")
    parser.add_argument("--note", default="")
    parser.add_argument("--group", default=os.environ.get("MODEL_PACKAGE_GROUP", "ticket-triage-models"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()
    args.group = group_name(args.group)

    sm = boto3.client("sagemaker", region_name=args.region)
    s3 = boto3.client("s3", region_name=args.region)

    if args.action == "list":
        summaries = sm.list_model_packages(ModelPackageGroupName=args.group, SortBy="CreationTime",
                                           SortOrder="Descending", MaxResults=20)["ModelPackageSummaryList"]
        for summary in summaries:
            package = sm.describe_model_package(ModelPackageName=summary["ModelPackageArn"])
            evaluation = read_evaluation(s3, package)
            metrics = {k: round(v["value"], 3) for k, v in evaluation.get("metrics", {}).items()}
            print("v%-3s %-22s %s\n     %s\n     model_version=%s metrics=%s\n" % (
                summary["ModelPackageVersion"], summary["ModelApprovalStatus"],
                summary["CreationTime"].strftime("%Y-%m-%d %H:%M"), summary["ModelPackageArn"],
                evaluation.get("model_version"), metrics))
        return

    if not args.arn:
        parser.error("give the model package ARN")
    status = "Approved" if args.action == "approve" else "Rejected"
    sm.update_model_package(ModelPackageArn=args.arn, ModelApprovalStatus=status,
                            ApprovalDescription=args.note or status)
    print("%s: %s" % (status, args.arn))


if __name__ == "__main__":
    main()