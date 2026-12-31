# Runbook: every step, with the evidence to capture

Tick the boxes as you go. Evidence files go in `docs/evidence/` (list and marks: [evidence/README.md](evidence/README.md)).
Region: **Asia Pacific (Mumbai) `ap-south-1`**, fixed by the account type.

## Before every session

```bash
cd <repo folder>
source .venv/bin/activate            # Windows Git Bash: source .venv/Scripts/activate
set -a; source .env; set +a          # load settings; without this, scripts fall back to us-east-1
aws sts get-caller-identity          # if this fails: aws login  (sign-ins last 12 hours)
```

Saving terminal output: add `2>&1 | tee docs/evidence/<file>.txt` (use `tee -a` to append).
Screenshots: Cmd+Shift+4 (Mac) or Win+Shift+S (Windows). Crop out your name, email, account menu and terminal prompt.

---

## Phase 0: One-time setup (done)

- [x] AWS account (new experience), AWS CLI 2.32+, `aws login`, region `ap-south-1`
- [x] GitHub repo pushed; GitHub CLI signed in
- [x] `bash scripts/bootstrap_aws.sh <you>/<repo> ap-south-1` (stacks, `.env`, trust policy with repo IDs)
- [x] Seven GitHub **Variables** set; `MODEL_PACKAGE_GROUP` = `ticket-triage-models` (plain name, not the ARN)
- [x] `production` environment, limited to `main` (optionally: you as required reviewer)
- [x] Data downloaded and uploaded: `python scripts/prepare_data.py --upload s3://$ARTIFACT_BUCKET/data/raw/`
- [ ] `pip install -r requirements.txt` again: it now includes `botocore[crt]` (for `aws login` in Python) and `google-genai` (Gemini)

## Phase 1: Local checks (free)

- [ ] **1. Tests**
  ```bash
  python -m pytest 2>&1 | tee docs/evidence/a2-pytest.txt
  ```
  Evidence: `a2-pytest.txt` (68 passed, includes the local gate-failure test)

- [ ] **2. Baseline and thresholds** (done: 0.55 / 0.45 in `ml/src/common.py`)
  ```bash
  python scripts/local_gate_demo.py --input data/raw 2>&1 | tee docs/evidence/a2-local-gate.txt
  ```
  Evidence: `a2-local-gate.txt` (real model registered, useless model rejected)

- [ ] **3. Dataset PII scan**
  ```bash
  python scripts/scan_pii.py data/raw/tickets.csv 2>&1 | tee docs/evidence/b3-dataset-scan.txt
  ```
  Evidence: `b3-dataset-scan.txt` (masked examples only). Fill in the "training data" line of `DECISIONS.md`.

## Phase 2: Cloud training

Training runs as a processing job on `ml.t3.large` (`TRAIN_WITH = "processing"`), because the training-job quota is 0 and the increase was declined.

- [ ] **4. Quota evidence:** Service Quotas → Quota request history → screenshot the declined request.
  Evidence: `a1-training-quota-declined.png`

- [ ] **5. Train run (`logreg`).** The run already succeeded; save its evidence:
  - `a1-train-run.png`: the green job page
  - `a1-train-steps.png` (or `.txt`): end of the "Run the pipeline and wait for the result" log (search the log for `Pipeline finished`). Crop out the `Started: arn:...` line.
  - `a1-pipeline-steps.txt`: every step and its status, from the newest successful run:
    ```bash
    arn=$(aws sagemaker list-pipeline-executions --pipeline-name ticket-triage-pipeline \
      --query "PipelineExecutionSummaries[?PipelineExecutionStatus=='Succeeded'] | [0].PipelineExecutionArn" --output text)
    aws sagemaker list-pipeline-execution-steps --pipeline-execution-arn "$arn" \
      --query "PipelineExecutionSteps[].[StepName,StepStatus,StartTime,EndTime]" --output table \
      2>&1 | tee docs/evidence/a1-pipeline-steps.txt
    ```
  - Optional `a1-pipeline-graph.png`: SageMaker Studio → Pipelines → execution → Graph (needs a Studio domain)

- [ ] **6. Forced failure:** Actions → Train → Run workflow → `dummy`. It should go red, with `RejectCandidate` failed and nothing registered.
  Evidence: `a2-cloud-reject.png` (the failed run, with the "Release gate failed" message visible), and optionally the step list: run the step 5 command again with `'Failed'` in place of `'Succeeded'`, saving to `a2-cloud-reject-steps.txt`.

## Phase 3: Approve and deploy

- [ ] **7. Check the endpoint quota** (before deploying)
  ```bash
  aws service-quotas list-service-quotas --service-code sagemaker --region "$AWS_REGION" --output table \
    --query 'Quotas[?contains(QuotaName, `"erverless"`) || (contains(QuotaName, `"for endpoint usage"`) && Value > `0`)].[QuotaName, Value]'
  ```
  If the serverless values are 0, stop here: the deploy script needs a small change.

- [ ] **8. Registry before approval**
  ```bash
  python scripts/approve_model.py list 2>&1 | tee docs/evidence/a3-before-approve.txt
  ```
  Evidence: `a3-before-approve.txt` (v1 = PendingManualApproval). Copy v1's ARN.

- [ ] **9. Blocked deploy:** Actions → Deploy approved model → **Run workflow** (a new run, not "Re-run") with v1's ARN.
  Expected: `Deployment blocked: ... is PendingManualApproval, not Approved`.
  Evidence: `a4-blocked.png`

- [ ] **10. Approve** (script, or Studio → Models → Registered models → version → status dropdown)
  ```bash
  python scripts/approve_model.py approve <v1-arn> --note "macro F1 0.61, worst queue 0.51, checked confusion matrix"
  python scripts/approve_model.py list 2>&1 | tee docs/evidence/a3-after-approve.txt
  ```
  Evidence: `a3-after-approve.txt` (v1 = Approved); optional `a3-approve-ui.png`

- [ ] **11. Deploy:** Actions → Deploy approved model → Run workflow, ARN blank. Approve the review if asked. Takes ~5–10 min.
  Evidence: `a4-deploy-run.png` (green run + the "Deployed model version" summary)

- [ ] **12. Authenticated inference**
  ```bash
  python scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json 2>&1 | tee docs/evidence/a5-signed.txt
  bash scripts/unsigned_request.sh 2>&1 | tee docs/evidence/a5-unsigned.txt
  ```
  Evidence: `a5-signed.txt` (who signed, live model version, prediction), `a5-unsigned.txt` (HTTP 403)

- [ ] **13. Rollback:** explained in `DECISIONS.md`; no live drill needed.
  Optional extra evidence: run Train again → approve v2 → deploy → then redeploy v1's ARN and save `invoke_endpoint.py` output as `a6-rollback.txt`.

## Phase 4: Foundation model (Gemini API)

Bedrock can't be used: every on-demand Bedrock quota on the account is 0. The foundation model is the Gemini API's free tier instead; see `DECISIONS.md`.

- [ ] **14. Get a key and choose the model**
  1. Go to https://aistudio.google.com/apikey, sign in with your Google account and click **Create API key**. Don't set up billing; the key stays on the free tier.
  2. Open `.env` in an editor and fill in `GEMINI_API_KEY=` (don't type the key on the command line, where it stays in your shell history). Never screenshot it or paste it anywhere.
  3. Install the SDK and list the models your key can use:
     ```bash
     pip install -r requirements.txt
     set -a; source .env; set +a
     python -c "from google import genai; [print(m.name) for m in genai.Client().models.list() if 'flash' in m.name]"
     ```
  4. Pick a **Flash-Lite** model (fast, and on the free tier). Put its name in `.env` as `GEMINI_MODEL_ID=` without the `models/` prefix, e.g. `gemini-2.5-flash-lite`, and reload `.env`. Your free limits per model are at https://aistudio.google.com/rate-limit.
  5. Test with the fake routing model:
     ```bash
     python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:ok --llm gemini
     ```
     T-1001 and T-1002 should show `"brief_status": "ok"`. If not, the fallback reason says why (table at the end).
  6. Commit and push the code changes (`app/`, `tests/`, `requirements.txt`, `.env.example`, docs). CI must stay green. `.env` must not appear in `git status`.

- [ ] **15. Full workflow with the real model and endpoint**
  ```bash
  python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm gemini --show-redacted \
    2>&1 | tee docs/evidence/b1-gemini-brief.txt
  ```
  Evidence: `b1-gemini-brief.txt`:
  - T-1001 and T-1002: routed by your endpoint, a valid brief from Gemini, `redacted_text` showing placeholders, `sent_to` listing both services, and PII counts
  - T-1003: `input blocked: possible prompt injection`, and `sent_to` shows only the routing endpoint (never sent to Gemini)
  - T-1004: `rejected_input`

  Optional: `b1-ai-studio-usage.png`, the usage page in AI Studio showing your requests. Make sure no key is visible.

- [ ] **16. Output validation**
  ```bash
  python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:ok --llm fake:bad_then_ok 2>&1 | tee docs/evidence/b2-validation.txt
  python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:ok --llm fake:bad_json 2>&1 | tee -a docs/evidence/b2-validation.txt
  ```
  Evidence: `b2-validation.txt`: in the first run, T-1001 shows `"model_attempts": 2` with `"brief_status": "ok"` (invalid reply retried, then accepted); second run `model reply failed validation 2 times` (fallback)

- [ ] **17. PII protection score** (uses the real test split from step 2; if you've since run `local_gate_demo.py` without `--input data/raw`, run step 2 again first)
  ```bash
  python scripts/inject_pii.py --input build/gate-demo/data/test/test.csv --count 40 2>&1 | tee docs/evidence/b3-pii-eval.txt
  # second layer, for names mentioned mid-sentence (the regex layer only finds names after greetings and sign-offs):
  pip install presidio-analyzer && python -m spacy download en_core_web_lg     # a few hundred MB
  python scripts/inject_pii.py --input build/gate-demo/data/test/test.csv --count 40 --presidio 2>&1 | tee -a docs/evidence/b3-pii-eval.txt
  ```
  Evidence: `b3-pii-eval.txt` (both runs). Fill in the PII numbers in `DECISIONS.md`.

  If the Presidio run finds more names and still removes nothing from the untouched tickets, switch it on in the app: set `PII_USE_PRESIDIO=true` in `.env`. The app then uses both layers for every ticket, and refuses to start if Presidio isn't installed. Run step 15 again afterwards, so its evidence matches.

  Optional, needs the endpoint: send 5 of those real tickets with fake details through the whole app:
  ```bash
  python -c "import json; t=json.load(open('build/pii_eval/tickets_with_injected_pii.json')); json.dump(t[:5], open('build/pii_eval/sample5.json','w'), indent=2)"
  python -m app.triage build/pii_eval/sample5.json --classifier endpoint --llm gemini --show-redacted \
    2>&1 | tee docs/evidence/b3-real-tickets-gemini.txt
  ```
  Evidence: `b3-real-tickets-gemini.txt` (placeholders in `redacted_text`; no personal details in the briefs)

- [ ] **18. Output safety**
  ```bash
  python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:ok --llm fake:unsafe 2>&1 | tee docs/evidence/b4-unsafe-blocked.txt
  python -m app.triage tests/fixtures/tickets_with_pii.json --classifier fake:ok --llm fake:guardrail 2>&1 | tee -a docs/evidence/b4-unsafe-blocked.txt
  python -m pytest tests/test_gemini.py tests/test_briefing.py -v 2>&1 | tee docs/evidence/b4-safety-tests.txt
  ```
  Evidence: `b4-unsafe-blocked.txt` (a reply promising a refund and leaking an email is blocked; a reply stopped by the safety filter falls back), `b4-safety-tests.txt` (Gemini safety settings sent on every call; blocked prompts and replies handled; injection tickets never sent)

- [ ] **19. Real dependency failures**
  ```bash
  LLM_TIMEOUT_SECONDS=0.01 python -m app.triage tests/fixtures/breaker_demo_tickets.json --classifier endpoint --llm gemini 2>&1 | tee docs/evidence/b5-failures.txt
  GEMINI_MODEL_ID=not-a-model python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm gemini 2>&1 | tee -a docs/evidence/b5-failures.txt
  GEMINI_API_KEY=not-a-real-key python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm gemini 2>&1 | tee -a docs/evidence/b5-failures.txt
  ENDPOINT_NAME=does-not-exist python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm fake:ok 2>&1 | tee -a docs/evidence/b5-failures.txt
  ```
  Evidence: `b5-failures.txt`:
  - real timeout: B-2001 to B-2003 time out, the breaker opens, and B-2004 and B-2005 skip the model at once (routing still works)
  - bad model ID → `model_not_found`; bad key → `access_denied`; both fall back
  - endpoint missing → `manual_review`, and the brief is still produced

  If you hit Gemini's free limit during a demo (HTTP 429), that's also real evidence: the reason shows `throttled`.

## Phase 5: Documentation and submission

- [ ] **20. Decision note:** fill every `[bracket]` in `docs/DECISIONS.md` (model name, PII scores, dataset scan, required reviewers). Keep it to about one page.
- [ ] **21. README:** fill "Reused code and own contributions" (workshop ideas, dataset, AI assistance as your university requires). Put your name in `LICENSE`.
- [ ] **22. Diagrams:** paste each diagram from `docs/architecture.md` into mermaid.live → download PNG → save as `docs/architecture-build.png` and `docs/architecture-runtime.png`.
- [ ] **23. Mask and commit the evidence**
  ```bash
  acct=$(aws sts get-caller-identity --query Account --output text)
  me=$(aws sts get-caller-identity --query Arn --output text | awk -F/ '{print $NF}')
  grep -rlE --include='*.txt' "$acct|$me" docs/evidence | xargs -r sed -i '' -e "s|$acct|<account-id>|g" -e "s|$me|<you>|g"   # Mac
  # Linux / Git Bash: use  sed -i  instead of  sed -i ''
  grep -rlE "$acct|$me" docs/evidence || echo "text files clean"
  git grep -nE "AIza[0-9A-Za-z_-]{30,}" && echo "STOP: an API key is in a tracked file" || echo "no API key in tracked files"
  grep -rlE "AIza[0-9A-Za-z_-]{30,}" docs/evidence && echo "STOP: an API key is in the evidence" || echo "evidence has no API key"
  git check-ignore .env && git status
  git add docs README.md LICENSE && git commit -m "Evidence and documentation" && git push
  ```
  This only fixes text files. Screenshots must be cropped by hand: open each one and check for the account ID, your name or email, and ARNs.
- [ ] **24. Demo video (5 minutes or less)**, while the endpoint is live. Order: [evidence/README.md](evidence/README.md#suggested-5-minute-demo). Add the link to the README.
- [ ] **25. Submit** per the brief: proposal, repo link, decision note, video, evidence.

## Phase 6: Clean up

- [ ] **26. Right after the video**, stop the endpoint (the only resource that can keep costing):
  ```bash
  python scripts/cleanup.py           # shows what will be deleted
  python scripts/cleanup.py --yes
  ```
- [ ] **27. When the assessment is marked**, remove everything else:
  ```bash
  aws sagemaker delete-pipeline --pipeline-name ticket-triage-pipeline
  aws sagemaker list-model-packages --model-package-group-name ticket-triage-models \
    --query "ModelPackageSummaryList[].ModelPackageArn" --output text \
    | tr '\t' '\n' | xargs -I{} aws sagemaker delete-model-package --model-package-name {}
  aws s3 rm "s3://$ARTIFACT_BUCKET" --recursive
  aws cloudformation delete-stack --stack-name ticket-triage-guardrail
  aws cloudformation delete-stack --stack-name ticket-triage-base
  ```
  Then check SageMaker → Inference → Endpoints is empty, and delete the Gemini API key at https://aistudio.google.com/apikey.

---

## What creates what

Nothing in AWS is clicked together by hand; every AWS resource comes from a template or a script.

| Resource | Created by | Deleted by |
|---|---|---|
| S3 bucket, SageMaker execution role, Model Registry group, GitHub OIDC provider + role | `infra/base.yaml` (via `bootstrap_aws.sh`) | Step 27 |
| Bedrock guardrail + version (unused with Gemini) | `infra/guardrail.yaml` (via `bootstrap_aws.sh`) | Step 27 |
| Gemini API key (outside AWS) | You, in Google AI Studio (step 14) | Step 27 |
| Pipeline definition, processing jobs, model versions (Pending) | `train.yml` → `scripts/run_pipeline.py` | Step 27 (jobs end by themselves) |
| Approval status | `scripts/approve_model.py` (or Studio) | n/a |
| SageMaker models, EndpointConfigs, serverless endpoint | `deploy.yml` → `scripts/deploy.py` | Step 26 (`cleanup.py`) |
| `.env` (local only, never committed) | `bootstrap_aws.sh` | You |

## If something fails

| Symptom | Fix |
|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | Open the "Show the OIDC subject" step; compare with the trust policy; re-run `bootstrap_aws.sh` with `GITHUB_OWNER_ID` / `GITHUB_REPOSITORY_ID` set |
| `account-level service limit ... is 0 Instances` | Use a type with quota (`aws service-quotas list-service-quotas ...`); change it in `ml/pipeline.py` |
| `Missing Dependency ... botocore[crt]` | `pip install "botocore[crt]"` |
| `Package belongs to ticket-triage-models, expected arn:...` | Set `MODEL_PACKAGE_GROUP` to `ticket-triage-models` (GitHub variable and `.env`) |
| Old error after a fix | Start a new run with **Run workflow**; "Re-run" reuses the old commit |
| Script talks to `us-east-1` | `set -a; source .env; set +a` |
| Credentials expired | `aws login` |
| Fallback reason `model call failed: access_denied` (Gemini) | Wrong or deleted key in `GEMINI_API_KEY`; reload `.env` |
| `model call failed: model_not_found` | `GEMINI_MODEL_ID` not in the list from step 14 (leave out `models/`) |
| `model call failed: throttled` | Free limit reached: wait a minute (or until the daily reset), or pick another Flash-Lite model |
| `model call failed: truncated` or `timeout` with a normal timeout | The model is "thinking": set `GEMINI_THINKING_LEVEL=minimal` in `.env`, or use a Flash-Lite model |
| `model call failed: bad_request` | Add `GOOGLE_GENAI_API_VERSION=beta` to `.env` and try again |