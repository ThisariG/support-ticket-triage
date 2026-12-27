#!/usr/bin/env bash
# Send a request to the endpoint WITHOUT AWS credentials.
# Expected: HTTP 403 (missing authentication token). Use this as evidence that
# inference is authenticated; scripts/invoke_endpoint.py shows the signed call.
set -euo pipefail
region="${AWS_REGION:-us-east-1}"
endpoint="${ENDPOINT_NAME:-ticket-triage}"
url="https://runtime.sagemaker.${region}.amazonaws.com/endpoints/${endpoint}/invocations"

echo "POST ${url} (no signature)"
curl -sS -o /tmp/unsigned-response.txt -w "HTTP %{http_code}\n" -X POST "$url" \
  -H "Content-Type: application/json" \
  --data '{"subject": "Service is down", "body": "Nobody can log in."}'
cat /tmp/unsigned-response.txt; echo
