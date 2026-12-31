# Support Ticket Triage — Applied AI Deployment prototype

A support desk receives tickets. A **custom ML model** (deployed on SageMaker) routes each ticket to the right queue, and a **managed foundation model** (Google's Gemini API) writes a short handover brief for the engineer. Personal data is removed before anything leaves the app, model output is validated and checked before anyone sees it, and every dependency failure falls back to a safe default.

- Architecture: [docs/architecture.md](docs/architecture.md)
- Technical decision note (one page): [docs/DECISIONS.md](docs/DECISIONS.md)
- Proposal: [docs/proposal.md](docs/proposal.md)
- Runbook (setup order, rollback, failure demos, cleanup): [docs/runbook.md](docs/runbook.md)
- Evidence checklist: [docs/evidence/README.md](docs/evidence/README.md)

## Repository layout

```
ml/
  src/                  code that runs inside SageMaker (Python 3.8-compatible)
    common.py           shared settings + release gate rule
    split.py            clean + split data           (pipeline step 1)
    train.py            TF-IDF + logistic regression (pipeline step 2)
    evaluate.py         metrics -> evaluation.json    (pipeline step 3)
    inference.py        endpoint request/response handlers
  pipeline.py           SageMaker Pipeline: split -> train -> evaluate -> gate -> register | fail
app/                    the ticket workflow (runs on your machine or any server)
  pii.py                redaction before text leaves the app (regex, optional Presidio)
  llm.py                Gemini API client (default) and Bedrock client (optional)
  schemas.py            input and output shapes (Pydantic)
  safety.py             input check (prompt injection) + output checks (leaked PII, promises, injection echoes)
  briefing.py           retry, validation, circuit breaker, fallback
  classifier.py         signed calls to the endpoint (or a local model)
  triage.py             end-to-end workflow + CLI
  fakes.py              simulated dependencies for tests and failure demos
scripts/                AWS setup, run pipeline, approve, deploy, invoke, cleanup, PII scan/evaluation, demos
infra/                  CloudFormation: base resources (+ optional Bedrock guardrail)
.github/workflows/      ci.yml (tests), train.yml (pipeline), deploy.yml (separate deploy)
data/sample/            synthetic tickets for tests and offline demos
tests/                  unit tests + fabricated PII fixtures
```

## 1. Try it offline (no AWS needed)

Python 3.11 recommended (3.10 at least, for the Gemini SDK).

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                        # all tests, incl. the gate failure test
python scripts/local_gate_demo.py                       # bad model rejected by the release gate
make demo            # local model + simulated foundation model, shows redacted text
make demo-failures   # unsafe output blocked, classifier down, model timeout
```

No `make`? Each target is one command; see the [Makefile](Makefile).

> The synthetic sample is easy (scores near 1.0). Real data will score lower; set the release thresholds from a baseline on the real data (see [docs/DECISIONS.md](docs/DECISIONS.md)).

## 2. AWS setup (once)

All AWS resources come from two CloudFormation templates plus the scripts, so nothing is clicked together by hand. The table of what creates what is in [docs/runbook.md](docs/runbook.md#what-creates-what), along with every step and the evidence to save at each one.

1. New AWS account on the Free plan, a budget alert, and the AWS CLI signed in.
2. Create the GitHub repo, then run `bash scripts/bootstrap_aws.sh <owner>/<repo>`. It deploys `infra/base.yaml` and `infra/guardrail.yaml`, writes `.env` and prints the GitHub variables to set.
3. Set those variables in GitHub (no secrets needed: GitHub signs in to AWS with OIDC) and create the `production` environment.
4. `pip install datasets && python scripts/prepare_data.py --upload s3://<bucket>/data/raw/`
5. Create a Gemini API key at https://aistudio.google.com/apikey and set `GEMINI_API_KEY` and `GEMINI_MODEL_ID` in `.env` (never commit it). The foundation model is Gemini because the new AWS account's Bedrock quotas are all 0; see [docs/DECISIONS.md](docs/DECISIONS.md).

## 3. Release flow

| Step | How | What it shows |
|---|---|---|
| Train + evaluate | Actions → **Train** (or `make pipeline`) | Automated cloud pipeline |
| Forced failure | Actions → **Train** with `dummy` (or `make pipeline-fail`) | Gate stops a bad model; nothing registered |
| Review + approve | `python scripts/approve_model.py list` then `approve <arn>` | Human approval in Model Registry |
| Deploy | Actions → **Deploy approved model** | Separate CD workflow; refuses unapproved versions |
| Signed call | `python scripts/invoke_endpoint.py tests/fixtures/smoke_ticket.json` | Authenticated inference + live model version |
| Unsigned call | `bash scripts/unsigned_request.sh` | Rejected with HTTP 403 |
| Rollback | [docs/DECISIONS.md](docs/DECISIONS.md#rollback) | Redeploy previous approved version, verify version |

## 4. Foundation model workflow

```bash
python -m app.triage tests/fixtures/tickets_with_pii.json --classifier endpoint --llm gemini --show-redacted
```

Failure and safety demos (simulated and real) are steps 16–19 of [docs/runbook.md](docs/runbook.md#phase-4-foundation-model-gemini-api).

### Testing PII protection

Fabricated personal details are added to **test** tickets only (never to training data), then the redactor is scored:

```bash
python scripts/local_gate_demo.py --input data/raw        # writes the test split to build/gate-demo/
python scripts/inject_pii.py --input build/gate-demo/data/test/test.csv --count 40            # regex layer
pip install presidio-analyzer && python -m spacy download en_core_web_lg
python scripts/inject_pii.py --input build/gate-demo/data/test/test.csv --count 40 --presidio # + Presidio
```

On the synthetic sample (120 tickets) the regex layer removes 100% of emails, phones, account IDs, card numbers, IPs and names after a greeting or sign-off, but only about 15% of "bare" names with nothing around them. Adding Presidio brings bare names to 100%, with no false alarms on the untouched control tickets. Run it on the real test split and report your own numbers.

## 5. Cost and cleanup

Uses serverless inference (pay per request) and `ml.t3.large` processing jobs; training runs as a processing job because the account's training-job quota is 0 (see [docs/DECISIONS.md](docs/DECISIONS.md)). When the evidence is captured: `python scripts/cleanup.py --yes`, then delete the CloudFormation stacks ([runbook](docs/runbook.md#phase-6-clean-up)).

## Data and licences

- Training data: [Tobi-Bueck/customer-support-tickets](https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets) (CC BY-NC 4.0), downloaded by `scripts/prepare_data.py`, not committed.
- `data/sample/` and `tests/fixtures/` are synthetic. All names, emails, phone numbers (555-01xx fiction range), IPs (203.0.113.0/24 documentation range) and the card number (a published test number) are fabricated.

## Reused code and own contributions

<!-- The brief requires this section. Fill it in honestly before submitting. -->

| Part | Source |
|---|---|
| Release pattern ideas (separate build and deploy, approval check before deploy, live version check after deploy) | Course workshop `sagemaker-ai-signal-to-action-workshop` (MIT). Ideas only; no code copied. |
| SageMaker Pipeline, deploy scripts, app, tests, infra | _Describe your own contribution here, including any AI assistance as your university's policy requires._ |
| Dataset | Tobi-Bueck/customer-support-tickets, CC BY-NC 4.0 |