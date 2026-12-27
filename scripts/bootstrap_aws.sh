#!/usr/bin/env bash
# One-time AWS setup. Run it yourself, with your own AWS credentials, from the repo root:
#
#   bash scripts/bootstrap_aws.sh <github-owner>/<github-repo> [region]
#
# It deploys the two CloudFormation stacks (infra/base.yaml, infra/guardrail.yaml),
# writes .env from the stack outputs, and prints the GitHub repository variables
# to set. Safe to re-run: unchanged stacks are left alone.
# Needs: AWS CLI v2 signed in (aws configure / aws sso login). Optional: GitHub CLI (gh)
# to look up the repo IDs that new repos need in the trust policy.
# Windows: run it from Git Bash or WSL.
set -euo pipefail

repo="${1:?usage: bash scripts/bootstrap_aws.sh <github-owner>/<github-repo> [region]}"
region="${2:-${AWS_REGION:-us-east-1}}"
project="ticket-triage"
base_stack="${project}-base"
guardrail_stack="${project}-guardrail"

echo "AWS identity: $(aws sts get-caller-identity --query Arn --output text)"
echo "Region:       ${region}"
echo "GitHub repo:  ${repo}"

# Repos created after 15 July 2026 put immutable IDs in the OIDC subject claim.
owner_id="${GITHUB_OWNER_ID:-}"
repo_id="${GITHUB_REPOSITORY_ID:-}"
if [[ -z "$owner_id" || -z "$repo_id" ]] && command -v gh >/dev/null 2>&1; then
  read -r owner_id repo_id < <(gh api "repos/${repo}" --jq '"\(.owner.id) \(.id)"')
fi
echo "GitHub IDs:   owner=${owner_id:-not set} repo=${repo_id:-not set}"
if [[ -z "$owner_id" || -z "$repo_id" ]]; then
  echo "WARNING: no repo IDs. Fine for repos created before 15 July 2026; newer repos need"
  echo "         GITHUB_OWNER_ID and GITHUB_REPOSITORY_ID set (gh api repos/${repo} --jq '.owner.id, .id')."
fi

overrides=("GitHubRepository=${repo}")
[[ -n "$owner_id" ]] && overrides+=("GitHubOwnerId=${owner_id}")
[[ -n "$repo_id" ]] && overrides+=("GitHubRepositoryId=${repo_id}")

# First run only: reuse the account's GitHub OIDC provider if one already exists.
# On re-runs the stack keeps its previous choice (do not flip it, or CloudFormation would delete the provider).
if ! aws cloudformation describe-stacks --region "$region" --stack-name "$base_stack" >/dev/null 2>&1; then
  existing=$(aws iam list-open-id-connect-providers \
    --query "OpenIDConnectProviderList[?ends_with(Arn, 'oidc-provider/token.actions.githubusercontent.com')].Arn" \
    --output text)
  if [[ -n "$existing" && "$existing" != "None" ]]; then
    echo "Reusing existing GitHub OIDC provider: ${existing}"
    overrides+=("CreateGitHubOidcProvider=false" "ExistingOidcProviderArn=${existing}")
  fi
fi

echo; echo "Deploying ${base_stack} ..."
aws cloudformation deploy --region "$region" --stack-name "$base_stack" \
  --template-file infra/base.yaml --capabilities CAPABILITY_NAMED_IAM \
  --no-fail-on-empty-changeset --parameter-overrides "${overrides[@]}"

echo; echo "Deploying ${guardrail_stack} ..."
aws cloudformation deploy --region "$region" --stack-name "$guardrail_stack" \
  --template-file infra/guardrail.yaml --no-fail-on-empty-changeset

output() {
  aws cloudformation describe-stacks --region "$region" --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text
}
bucket=$(output "$base_stack" ArtifactBucket)
exec_role=$(output "$base_stack" SageMakerExecutionRoleArn)
group=$(output "$base_stack" ModelPackageGroupName)
gh_role=$(output "$base_stack" GitHubActionsRoleArn)
guardrail_id=$(output "$guardrail_stack" GuardrailId)
guardrail_version=$(output "$guardrail_stack" GuardrailVersion)

model_id=""
if [[ -f .env ]]; then
  model_id=$(sed -n 's/^BEDROCK_MODEL_ID=//p' .env | head -1)
  cp .env .env.bak
  echo "Backed up the old .env to .env.bak"
fi

cat > .env <<EOF
# Written by scripts/bootstrap_aws.sh. Never commit this file.
AWS_REGION=${region}
ARTIFACT_BUCKET=${bucket}
SM_EXECUTION_ROLE_ARN=${exec_role}
MODEL_PACKAGE_GROUP=${group}
TRAINING_DATA_S3=s3://${bucket}/data/raw/
ENDPOINT_NAME=${project}
CONFIDENCE_THRESHOLD=0.6
# Pick a model offered in-Region for on-demand use (no cross-Region profiles on the Free plan)
BEDROCK_MODEL_ID=${model_id}
LLM_TIMEOUT_SECONDS=15
BEDROCK_GUARDRAIL_ID=${guardrail_id}
BEDROCK_GUARDRAIL_VERSION=${guardrail_version}
EOF
echo "Wrote .env"

cat <<EOF

Next steps
1. Set these GitHub repository variables (Settings -> Secrets and variables -> Actions -> Variables),
   or run the commands with the GitHub CLI:

   gh variable set AWS_REGION            --repo ${repo} --body "${region}"
   gh variable set AWS_ROLE_ARN          --repo ${repo} --body "${gh_role}"
   gh variable set SM_EXECUTION_ROLE_ARN --repo ${repo} --body "${exec_role}"
   gh variable set ARTIFACT_BUCKET       --repo ${repo} --body "${bucket}"
   gh variable set MODEL_PACKAGE_GROUP   --repo ${repo} --body "${group}"
   gh variable set TRAINING_DATA_S3      --repo ${repo} --body "s3://${bucket}/data/raw/"
   gh variable set ENDPOINT_NAME         --repo ${repo} --body "${project}"

2. Create the GitHub environment "production" (Settings -> Environments) and, optionally,
   add yourself as a required reviewer.
3. Upload the data:  pip install datasets && python scripts/prepare_data.py --upload s3://${bucket}/data/raw/
4. Set BEDROCK_MODEL_ID in .env.
EOF
