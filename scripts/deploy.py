"""Deploy an APPROVED model version to a serverless SageMaker endpoint.

Run by .github/workflows/deploy.yml (separate from training). Steps:
  1. pick the model version: the ARN you pass, or the newest Approved one
  2. refuse anything that is not Approved (and Completed)
  3. create a Model + serverless EndpointConfig, then create or update the endpoint
  4. wait, confirm the endpoint really switched to the new config
  5. smoke test with a signed request; the returned model_version must match
     the version recorded in that package's evaluation report

Rollback = run this again with the previous approved ARN (see docs/runbook.md).

    python scripts/deploy.py                       # newest approved version
    python scripts/deploy.py --model-package-arn arn:aws:sagemaker:...:model-package/ticket-triage-models/3
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]
SMOKE_TICKET = ROOT / "tests" / "fixtures" / "smoke_ticket.json"


class DeployError(Exception):
    pass


def group_name(value: str) -> str:
    """Accept a model package group's name or its ARN (CloudFormation's Ref returns the ARN)."""
    return value.rsplit("/", 1)[-1] if value.startswith("arn:") else value


def choose_package(sm, group: str, arn: str | None) -> dict:
    if not arn:
        approved = sm.list_model_packages(
            ModelPackageGroupName=group, ModelApprovalStatus="Approved",
            SortBy="CreationTime", SortOrder="Descending", MaxResults=1,
        )["ModelPackageSummaryList"]
        if not approved:
            raise DeployError("No Approved model versions in %s. Approve one first." % group)
        arn = approved[0]["ModelPackageArn"]
    package = sm.describe_model_package(ModelPackageName=arn)
    check_deployable(package, group)
    return package


def check_deployable(package: dict, group: str) -> None:
    if package.get("ModelPackageGroupName") != group:
        raise DeployError("Package belongs to %s, expected %s" % (package.get("ModelPackageGroupName"), group))
    if package.get("ModelApprovalStatus") != "Approved":
        raise DeployError("Deployment blocked: %s is %s, not Approved"
                          % (package["ModelPackageArn"], package.get("ModelApprovalStatus")))
    if package.get("ModelPackageStatus") != "Completed":
        raise DeployError("Deployment blocked: package status is %s" % package.get("ModelPackageStatus"))


def expected_version(s3, package: dict) -> str:
    uri = package["ModelMetrics"]["ModelQuality"]["Statistics"]["S3Uri"]
    bucket, key = uri.replace("s3://", "", 1).split("/", 1)
    report = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    return report["model_version"]


def resource_name(endpoint: str, package_version: int) -> str:
    return ("%s-v%d-%s" % (endpoint, package_version, time.strftime("%Y%m%d%H%M%S")))[:63]


def endpoint_exists(sm, name: str) -> bool:
    try:
        sm.describe_endpoint(EndpointName=name)
        return True
    except sm.exceptions.ClientError as error:
        if "Could not find endpoint" in str(error):
            return False
        raise


def smoke_test(runtime, endpoint: str, want_version: str) -> dict:
    body = SMOKE_TICKET.read_text(encoding="utf-8")
    response = runtime.invoke_endpoint(EndpointName=endpoint, ContentType="application/json",
                                       Accept="application/json", Body=body)
    result = json.loads(response["Body"].read())
    if result.get("model_version") != want_version:
        raise DeployError("Smoke test returned model_version=%r, expected %r"
                          % (result.get("model_version"), want_version))
    if not result.get("queue"):
        raise DeployError("Smoke test response has no queue: %s" % result)
    return result


def main() -> None:
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-package-arn", default=env("MODEL_PACKAGE_ARN") or None)
    parser.add_argument("--group", default=env("MODEL_PACKAGE_GROUP", "ticket-triage-models"))
    parser.add_argument("--endpoint-name", default=env("ENDPOINT_NAME", "ticket-triage"))
    parser.add_argument("--execution-role-arn", default=env("SM_EXECUTION_ROLE_ARN"))
    parser.add_argument("--region", default=env("AWS_REGION", "us-east-1"))
    parser.add_argument("--memory-mb", type=int, default=2048)
    parser.add_argument("--max-concurrency", type=int, default=2)
    args = parser.parse_args()
    if not args.execution_role_arn:
        parser.error("set --execution-role-arn or SM_EXECUTION_ROLE_ARN")
    args.group = group_name(args.group)

    sm = boto3.client("sagemaker", region_name=args.region)
    s3 = boto3.client("s3", region_name=args.region)
    runtime = boto3.client("sagemaker-runtime", region_name=args.region)

    try:
        package = choose_package(sm, args.group, args.model_package_arn)
        arn, version_number = package["ModelPackageArn"], package["ModelPackageVersion"]
        want_version = expected_version(s3, package)
        name = resource_name(args.endpoint_name, version_number)
        tags = [{"Key": "project", "Value": "ticket-triage"},
                {"Key": "model-package-version", "Value": str(version_number)},
                {"Key": "model-version", "Value": want_version[:256]}]
        print("Deploying %s (model_version %s) as %s" % (arn, want_version, name))

        sm.create_model(ModelName=name, ExecutionRoleArn=args.execution_role_arn,
                        Containers=[{"ModelPackageName": arn}], Tags=tags)
        sm.create_endpoint_config(
            EndpointConfigName=name, Tags=tags,
            ProductionVariants=[{
                "VariantName": "AllTraffic", "ModelName": name,
                "ServerlessConfig": {"MemorySizeInMB": args.memory_mb, "MaxConcurrency": args.max_concurrency},
            }],
        )
        if endpoint_exists(sm, args.endpoint_name):
            previous = sm.describe_endpoint(EndpointName=args.endpoint_name)["EndpointConfigName"]
            print("Updating endpoint (previous config: %s)" % previous)
            sm.update_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=name)
        else:
            previous = None
            sm.create_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=name, Tags=tags)

        sm.get_waiter("endpoint_in_service").wait(EndpointName=args.endpoint_name,
                                                  WaiterConfig={"Delay": 30, "MaxAttempts": 60})
        live = sm.describe_endpoint(EndpointName=args.endpoint_name)
        if live["EndpointConfigName"] != name:
            raise DeployError("Endpoint is still on %s (update failed: %s)"
                              % (live["EndpointConfigName"], live.get("FailureReason")))

        result = smoke_test(runtime, args.endpoint_name, want_version)
    except DeployError as error:
        print("DEPLOY FAILED:", error, file=sys.stderr)
        sys.exit(3)

    summary = {"endpoint": args.endpoint_name, "endpoint_config": name, "previous_config": previous,
               "model_package_arn": arn, "model_version": want_version, "smoke_test": result}
    print(json.dumps(summary, indent=2))
    if env("GITHUB_STEP_SUMMARY"):
        with open(env("GITHUB_STEP_SUMMARY"), "a") as f:
            f.write("### Deployed model version %s\n\n```json\n%s\n```\n" % (version_number, json.dumps(summary, indent=2)))


if __name__ == "__main__":
    main()