# Technical decision note

_One page. Replace the bracketed placeholders once you have real results._

## Architecture and implementation

- **SageMaker Pipelines + Model Registry + serverless endpoint** (AWS). Built with the SageMaker Python SDK v2 and the built-in scikit-learn container, so there are no custom Docker images to build and maintain.
- **Two workflows, two jobs.** `train.yml` builds and evaluates candidates but can only register them as *PendingManualApproval*. `deploy.yml` is separate and deploys only *Approved* versions. The GitHub role has an explicit Deny on `UpdateModelPackage`, so CI cannot approve its own models.
- **No stored cloud keys.** GitHub signs in to AWS through OIDC, and only the `main` branch and the `production` environment can assume the role.
- **Serverless inference** costs nothing while idle, which suits a prototype. The trade-off is a slow first request after idle (cold start), which is handled with a 30 s client timeout.
- **Simple model on purpose** (TF-IDF + logistic regression). The assessment is about release mechanics, and a simple model is fast, cheap and easy to explain.

## Model registration and release criteria

- **The gate** (pipeline ConditionStep, same rule in `ml/src/common.py`) requires both:
  - macro F1 ≥ **[0.xx]**, because every queue matters equally, not just the biggest one
  - lowest per-queue recall ≥ **[0.xx]**, because a queue the model almost never predicts means those tickets are always misrouted
- **How the thresholds were set:** [baseline result, e.g. "the majority-class baseline scores macro F1 0.07; the first logistic-regression run scored 0.xx; the threshold sits below the run, well above the baseline"].
- **A human approves** after reading the confusion matrix in `evaluation.json` (`scripts/approve_model.py list`).
- **Proof that the gate works:** `tests/test_release_gate.py` and `scripts/local_gate_demo.py` show a DummyClassifier being rejected locally. The `dummy` option on the Train workflow shows the same rejection in the cloud, ending at `RejectCandidate` with nothing registered.

## Foundation model safety controls

- **Before the call:** input is validated (length, required fields), then PII is redacted (emails, card numbers with a checksum test, phone numbers, account IDs, IP addresses, names after greetings and sign-offs). Placeholders replace values, and the mapping never leaves the app.
- **How well redaction works:** `scripts/inject_pii.py` adds fabricated details to [40] real test tickets and scores the redactor: [regex layer: 100% for emails, phones, account IDs, cards, IPs and cued names; bare names [x]%; with Presidio [y]%]. A fifth of the tickets are left untouched to count false alarms: [0].
- **Training data is not redacted:** [the dataset scan (`scripts/scan_pii.py`) found ...]. The classifier ignores placeholder tokens it never saw in training, so redacting at serving time does not change its predictions.
- **During the call:** a Bedrock guardrail adds content filters, a prompt-attack filter, PII masking with card numbers blocked, and an output-only topic that denies refund promises. Any guardrail intervention is treated as "do not trust this reply".
- **After the call:** the reply must parse as JSON and match the `TicketBrief` schema (extra keys are rejected, lengths are limited, and impact is low/medium/high). Invalid replies get one retry. Then the local checks run: no personal data in the output, no repeat of any redacted value, no refund or guarantee promises, and no echoed injection text.

## Failure handling

| Failure | Behaviour |
|---|---|
| Routing endpoint down or slow | Ticket goes to `manual_review`; the brief is still produced |
| Low confidence (< 0.6) | `manual_review` |
| Bedrock timeout / throttling / 5xx | botocore retries (standard mode, 3 attempts), then fallback brief |
| 3 consecutive Bedrock failures | Circuit breaker opens for 60 s, skipping the model (fallback immediately) |
| Invalid or unsafe output | Fallback brief, marked `needs_human_review` |
| Bad input | `rejected_input` with the validation errors |

The fallback never blocks routing and never contains un-redacted text.

## Rollback

1. Find the last good version: `python scripts/approve_model.py list`.
2. Reject the bad version so it can never be picked as "newest approved": `approve_model.py reject <bad-arn> --note "rollback: ..."`.
3. Run **Deploy approved model** with the previous ARN, or leave the ARN blank to take the newest version still approved.
4. **Verify:** the workflow confirms the endpoint switched to the new EndpointConfig, and the signed smoke test must return the `model_version` recorded in that package's evaluation report. `invoke_endpoint.py` then shows the registry version tag on the live endpoint.

Old models and EndpointConfigs are kept (not deleted on deploy), so a rollback needs no retraining.
