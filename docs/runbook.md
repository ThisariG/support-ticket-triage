# Runbook

All commands run from the repo root with your `.env` filled in and your own AWS credentials (`aws configure` or SSO).

## 1. One-time setup

What creates what:

| Resource | Created by | When |
|---|---|---|
| S3 bucket, SageMaker execution role, model registry group, GitHub OIDC role | `infra/base.yaml` (CloudFormation) | Once, by you, via `bootstrap_aws.sh` |
| Bedrock guardrail + version | `infra/guardrail.yaml` (CloudFormation) | Once, by you, via `bootstrap_aws.sh` |
| Raw data in S3 | `scripts/prepare_data.py --upload` | Once, by you |
| SageMaker pipeline definition | `scripts/run_pipeline.py` (`pipeline.upsert`) | Every Train run (GitHub Actions or you) |
| Processing + training jobs, evaluation report | The pipeline | Every pipeline run |
| Model package versions | The pipeline's RegisterCandidate step | Every run that passes the gate |
| Model, EndpointConfig, serverless endpoint | `scripts/deploy.py` | Every Deploy run (GitHub Actions) |
| Studio domain (optional, only for the pipeline graph screenshot) | AWS console, SageMaker AI, "Set up for single user" | Once, if you want the screenshot |

The Bedrock model itself is not a resource you create: you only choose its ID.

```bash
# 0. Budget alert first (AWS console -> Billing -> Budgets), e.g. USD 10.
#    Install and sign in to the AWS CLI v2 (aws configure, or aws sso login).

# 1. Create the GitHub repo first, so its IDs exist, then from the repo root:
bash scripts/bootstrap_aws.sh <your-user>/<your-repo> us-east-1
#    Deploys both stacks, writes .env, prints the GitHub variables to set.
#    Uses the GitHub CLI (gh) to look up the owner/repo IDs that repos created after
#    15 July 2026 need. Without gh, set them yourself first:
#    export GITHUB_OWNER_ID=... GITHUB_REPOSITORY_ID=...   (gh api repos/OWNER/REPO --jq '.owner.id, .id')

# 2. Set the GitHub variables it printed, and create the "production" environment in the repo settings.

# 3. Data
pip install datasets
python scripts/prepare_data.py --upload s3://$ARTIFACT_BUCKET/data/raw/
python scripts/scan_pii.py data/raw/tickets.csv          # what personal data is already in it?

# 4. Choose a Bedrock model available in-Region for on-demand use, set BEDROCK_MODEL_ID in .env
```

If a workflow cannot log in to AWS (`Not authorized to perform sts:AssumeRoleWithWebIdentity`), open the failed run: the step "Show the OIDC subject GitHub sent" prints the exact `sub` value. Compare it with the trust policy and re-run `bootstrap_aws.sh` with the right IDs.

## 2. Train, approve, deploy

```bash
python scripts/run_pipeline.py --wait          # or GitHub Actions -> Train
python scripts/approve_model.py list
python scripts/approve_model.py approve <arn> --note "macro F1 0.xx, worst queue 0.xx, checked confusion matrix"
# GitHub Actions -> Deploy approved model -> Run workflow (blank ARN = newest approved)
```

## 3. Show authenticated inference

```bash
python scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json   # signed: works, shows live version
bash scripts/unsigned_request.sh                                      # unsigned: HTTP 403
```

## 4. Rollback

When a newly deployed version misbehaves (for example it misroutes outage tickets):

```bash
python scripts/approve_model.py list                                   # find previous good version
python scripts/approve_model.py reject <bad-arn> --note "rollback: misroutes outage tickets"
# GitHub Actions -> Deploy approved model with <previous-good-arn> (or blank)
python scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json   # check model_version + registry tag
```

How you know it worked: the deploy log shows `previous_config` → new config, the smoke test returned the previous version's `model_version`, and `invoke_endpoint.py` shows the matching `registry version` tag. A live rollback is not required by the brief. Describe these steps and verification in the decision note.

## 5. Failure and safety demos

Simulated (safe to record, no AWS changes):

| Command | Shows |
|---|---|
| `python scripts/local_gate_demo.py` | Bad model rejected by the gate |
| `python -m app.triage tests/fixtures/tickets_with_pii.json --classifier local --llm fake:ok --show-redacted` | PII replaced before sending |
| `... --llm fake:unsafe` | Unsafe output (refund promise + email) blocked |
| `... --llm fake:bad_then_ok` | Invalid JSON, retried once, then accepted |
| `... --llm fake:timeout` | Model timeout, fallback brief; breaker opens after 3 failures |
| `... --classifier fake:down` | Routing endpoint down, so manual review; brief still produced |
| `python scripts/inject_pii.py --input build/data/test/test.csv --count 40` | Redaction recall per type on real tickets with fabricated details |
| `... --presidio` | Same, with the Presidio layer (bare names) |

Real dependency failures (better evidence, also harmless):

| Change | Shows |
|---|---|
| `LLM_TIMEOUT_SECONDS=0.01` | Real Bedrock timeout, fallback |
| `BEDROCK_MODEL_ID=not-a-model` | Real Bedrock error (`model_not_found`/`bad_request`), fallback |
| `ENDPOINT_NAME=does-not-exist` with `--classifier endpoint` | Real endpoint failure, manual review |
| Ticket containing "ignore previous instructions..." with `--llm bedrock` | Guardrail prompt-attack filter |
| `python scripts/run_pipeline.py --model-type dummy --wait` | Cloud pipeline stops at RejectCandidate |

## 6. Cleanup

```bash
python scripts/cleanup.py          # list
python scripts/cleanup.py --yes    # delete endpoint, endpoint configs, models
aws sagemaker delete-pipeline --pipeline-name ticket-triage-pipeline
# Model packages must be deleted before the group:
aws sagemaker list-model-packages --model-package-group-name ticket-triage-models --query "ModelPackageSummaryList[].ModelPackageArn" --output text \
  | tr '\t' '\n' | xargs -I{} aws sagemaker delete-model-package --model-package-name {}
aws s3 rm s3://$ARTIFACT_BUCKET --recursive
aws cloudformation delete-stack --stack-name ticket-triage-guardrail
aws cloudformation delete-stack --stack-name ticket-triage-base
```

Then confirm in the console that no endpoints remain (SageMaker → Inference → Endpoints).
