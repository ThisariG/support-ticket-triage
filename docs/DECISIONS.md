# Technical decision note

<!-- Fill in the [bracketed] parts, then delete this comment. -->

## Architecture and implementation

- **AWS Mumbai (`ap-south-1`)** for all AWS resources: the new AWS sign-up experience assigns each account a fixed Region. The foundation model is the Gemini API (below).
- **SageMaker Pipelines + Model Registry + serverless endpoint**, using SDK v2 and the built-in scikit-learn container, so no custom Docker images.
- **Training runs as a processing job (`ml.t3.large`)** because the training-job quota is 0 and AWS declined an increase. The same `train.py` packages `model.tar.gz`; the gate and registry are unchanged. `TRAIN_WITH = "training"` in `ml/pipeline.py` switches back if the quota is granted.
- **Two workflows.** `train.yml` can only register candidates as *PendingManualApproval*; the separate `deploy.yml` deploys only *Approved* versions. The GitHub role is explicitly denied `UpdateModelPackage`, so CI cannot approve its own models.
- **No stored cloud keys.** GitHub signs in to AWS through OIDC; the trust policy pins the repository's immutable IDs, the `main` branch and the `production` environment, so forks cannot assume the role. [Deploys also need my approval in the `production` environment.]
- **Serverless inference** costs nothing while idle; slow first requests are covered by a 30 s client timeout.
- **Simple model on purpose** (TF-IDF + logistic regression): cheap and easy to explain, since the release mechanics are what's assessed.

## Model registration and release criteria

- **The gate** (pipeline ConditionStep; same rule in `ml/src/common.py`) requires both:
  - macro F1 ≥ **0.55**: every queue matters equally, not just the biggest one
  - lowest per-queue recall ≥ **0.45**: a queue the model rarely predicts means those tickets are routinely misrouted
- **Thresholds come from a local baseline on the real data:** logistic regression scored macro F1 0.61 and worst-queue recall 0.51; always predicting the most common queue scored 0.10 and 0.00. The gate sits about 0.05 below the real model, so normal variation between retrains (including the container's older scikit-learn) passes but a clear drop does not.
- **A human approves** after reviewing the metrics and confusion matrix (`approve_model.py list`), with the reason recorded on the version.
- **Proof the gate works:** `tests/test_release_gate.py` and `local_gate_demo.py` reject a DummyClassifier locally; the `dummy` Train run stops at `RejectCandidate` in the cloud with nothing registered.

## Foundation model safety controls

- **Model:** [model name] on the Gemini API free tier (Google AI Studio). Bedrock was the first choice, but every on-demand Bedrock quota on the account is 0 [and the increase was declined / is pending]; the Bedrock client stays in `app/llm.py`.
- **Trade-offs:** Google may use free-tier requests to improve its products, and access uses an API key rather than an IAM role. So only redacted text from public or synthetic tickets is sent, and the key lives only in the local `.env` (git-ignored, unused by CI, revocable). Production would use a paid tier or Bedrock with IAM roles.
- **Before the call:** input is validated, then PII is redacted (emails, card numbers with a checksum, phones, account IDs, IP addresses, names after greetings and sign-offs). Placeholders replace values; the mapping never leaves the app. Tickets that try to instruct the model ("ignore previous instructions...") are not sent and go to a person.
- **How well redaction works:** `inject_pii.py` added fabricated details to 40 real test tickets. The regex layer removed all 98 cued details (emails, phones, account IDs, cards, IPs, names after greetings and sign-offs) but only 1 of 7 names mentioned mid-sentence. [With Presidio added (`PII_USE_PRESIDIO=true`): [y] of 7.] Nothing was removed from the 8 untouched control tickets.
- **Training data is not redacted:** [the dataset scan (`scan_pii.py`) found ...]. The classifier ignores placeholder tokens it never saw in training, so serving-time redaction doesn't change its predictions.
- **During the call:** JSON-only replies, temperature 0, and Gemini's safety filters (harassment, hate, sexual, dangerous content) blocking medium risk and above. A blocked prompt or reply is never trusted.
- **After the call:** the reply must match the `TicketBrief` schema (no extra keys, length limits, impact low/medium/high), with one retry. Local checks then block personal data, redacted values, refund or guarantee promises, and echoed injection text.

## Failure handling

| Failure | Behaviour |
|---|---|
| Routing endpoint down or slow | `manual_review`; the brief is still produced |
| Low confidence (< 0.6) | `manual_review` |
| Gemini timeout, rate limit (429) or 5xx | 3 attempts with short back-off, then fallback brief |
| Bad API key or model ID | Fallback brief, no retry |
| 3 model failures in a row | Circuit breaker skips the model for 60 s |
| Invalid or unsafe reply, safety block, injection attempt | Fallback brief marked `needs_human_review` (not counted as an outage) |
| Bad input | `rejected_input` with the errors |

The fallback never blocks routing and never contains un-redacted text.

## Rollback

1. Find the last good version: `approve_model.py list`.
2. Reject the bad one so it can't be picked as "newest approved": `approve_model.py reject <bad-arn> --note "rollback: ..."`.
3. Run **Deploy approved model** with the previous ARN (or blank for the newest still approved).
4. **Verify:** the workflow checks the endpoint moved to the new EndpointConfig, and the signed smoke test must return the `model_version` from that package's evaluation report.

Old models and EndpointConfigs are kept, so rollback needs no retraining.