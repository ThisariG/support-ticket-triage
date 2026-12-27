"""Call the deployed endpoint with an IAM-signed (SigV4) request.

    python scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json
    python scripts/invoke_endpoint.py --text "The platform has been down for two hours"

Prints who signed the request, the endpoint's live model version and the prediction.
Compare with scripts/unsigned_request.sh, which sends the same request
without a signature and is rejected.
"""

from __future__ import annotations

import argparse
import json
import os
import time

import boto3


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ticket", nargs="?", help="JSON file with subject/body")
    parser.add_argument("--text")
    parser.add_argument("--endpoint-name", default=os.environ.get("ENDPOINT_NAME", "ticket-triage"))
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()
    if args.text:
        body = json.dumps({"text": args.text})
    elif args.ticket:
        with open(args.ticket, encoding="utf-8") as f:
            body = f.read()
    else:
        parser.error("give a ticket file or --text")

    session = boto3.Session(region_name=args.region)
    print("Signed by:", session.client("sts").get_caller_identity()["Arn"])
    sm = session.client("sagemaker")
    endpoint = sm.describe_endpoint(EndpointName=args.endpoint_name)
    tags = {t["Key"]: t["Value"] for t in sm.list_tags(ResourceArn=endpoint["EndpointArn"])["Tags"]}
    print("Endpoint: %s | status %s | config %s | registry version %s"
          % (args.endpoint_name, endpoint["EndpointStatus"], endpoint["EndpointConfigName"],
             tags.get("model-package-version", "?")))

    started = time.time()
    response = session.client("sagemaker-runtime").invoke_endpoint(
        EndpointName=args.endpoint_name, ContentType="application/json", Accept="application/json", Body=body)
    result = json.loads(response["Body"].read())
    print("Latency: %.0f ms" % ((time.time() - started) * 1000))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
