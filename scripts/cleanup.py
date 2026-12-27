"""Delete the endpoint and every model/endpoint config this project created.

Capture your evidence first. Then:

    python scripts/cleanup.py            # shows what would be deleted
    python scripts/cleanup.py --yes      # deletes it

The S3 bucket, model registry, pipeline, guardrail and IAM roles are removed
by deleting the CloudFormation stacks (see docs/runbook.md).
"""

from __future__ import annotations

import argparse
import os

import boto3


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint-name", default=os.environ.get("ENDPOINT_NAME", "ticket-triage"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    sm = boto3.client("sagemaker", region_name=args.region)
    prefix = args.endpoint_name + "-v"

    endpoints = [e["EndpointName"] for e in sm.list_endpoints(NameContains=args.endpoint_name)["Endpoints"]
                 if e["EndpointName"] == args.endpoint_name]
    configs = [c["EndpointConfigName"] for c in sm.get_paginator("list_endpoint_configs")
               .paginate(NameContains=prefix).build_full_result()["EndpointConfigs"]]
    models = [m["ModelName"] for m in sm.get_paginator("list_models")
              .paginate(NameContains=prefix).build_full_result()["Models"]]

    print("Endpoints:", endpoints or "none")
    print("Endpoint configs:", configs or "none")
    print("Models:", models or "none")
    if not args.yes:
        print("\nNothing deleted. Re-run with --yes to delete these.")
        return
    for name in endpoints:
        sm.delete_endpoint(EndpointName=name)
        sm.get_waiter("endpoint_deleted").wait(EndpointName=name)
    for name in configs:
        sm.delete_endpoint_config(EndpointConfigName=name)
    for name in models:
        sm.delete_model(ModelName=name)
    print("Deleted.")


if __name__ == "__main__":
    main()
