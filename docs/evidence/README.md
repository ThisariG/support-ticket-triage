# Evidence checklist

Save screenshots and logs in this folder as you go, because the cloud resources get deleted at the end. Step numbers refer to [docs/runbook.md](../runbook.md).
Before committing: mask the account ID and your name in text files (runbook step 23), and crop screenshots by hand.

## A. Model deployment and inference (50)

| Criterion | Marks | Evidence | File | Step |
|---|---|---|---|---|
| Automated cloud ML pipeline | 10 | Train workflow run; pipeline steps all Succeeded; declined training quota (why training is a processing job) | `a1-train-run.png`, `a1-train-steps.png`, `a1-pipeline-steps.txt`, `a1-training-quota-declined.png` (optional `a1-pipeline-graph.png`) | 4, 5 |
| Evaluation gate + failure test | 10 | Tests; local gate demo (useless model rejected); cloud `dummy` run stopped at RejectCandidate | `a2-pytest.txt`, `a2-local-gate.txt`, `a2-cloud-reject.png` (optional `a2-cloud-reject-steps.txt`) | 1, 2, 6 |
| Registry, versioning, approval | 10 | Registry list before (Pending) and after (Approved), with the approval note | `a3-before-approve.txt`, `a3-after-approve.txt` (optional `a3-approve-ui.png`) | 8, 10 |
| Separate CI/CD deployment | 10 | Deploy refused for an unapproved version; deploy of the approved version | `a4-blocked.png`, `a4-deploy-run.png` | 9, 11 |
| Authenticated inference + verification | 7 | Signed call showing the live model version; unsigned call refused (HTTP 403) | `a5-signed.txt`, `a5-unsigned.txt` | 12 |
| Rollback strategy | 3 | Rollback section of the decision note (optional live drill) | `docs/DECISIONS.md` (optional `a6-rollback.txt`) | 13 |

## B. Foundation model integration (40)

| Criterion | Marks | Evidence | File | Step |
|---|---|---|---|---|
| Managed FM integration + relevance | 10 | Real tickets through the endpoint and Gemini: briefs, routing, redacted text sent | `b1-gemini-brief.txt` (optional `b1-ai-studio-usage.png`) | 14, 15 |
| Output validation | 8 | Invalid reply retried then accepted; twice invalid → fallback | `b2-validation.txt` | 16 |
| Sensitive data protection | 8 | Dataset scan; injected-PII scores (regex, then Presidio); redacted text in `b1-gemini-brief.txt` | `b3-dataset-scan.txt`, `b3-pii-eval.txt` | 3, 15, 17 |
| Output safety + guardrails | 8 | Unsafe reply blocked; safety-filter block handled; safety tests; injection ticket (T-1003) never sent, in `b1-gemini-brief.txt` | `b4-unsafe-blocked.txt`, `b4-safety-tests.txt` | 15, 18 |
| Dependency failure handling | 6 | Real Gemini timeout opening the circuit breaker; bad model ID and key; missing endpoint | `b5-failures.txt` | 19 |

## C. Documentation (10)

| Criterion | Marks | Evidence | Step |
|---|---|---|---|
| Architecture diagram | 3 | `docs/architecture.md` + `docs/architecture-build.png`, `docs/architecture-runtime.png` | 22 |
| Repo, config, instructions | 3 | README (with reused code vs own work), `.env.example`, workflows, infra, `docs/DECISIONS.md` | 20, 21 |
| Demo + evidence | 4 | Video (5 minutes or less) + this folder | 24 |

## Suggested 5-minute demo

1. (0:00) Problem and architecture diagram, 30 s
2. (0:30) Train run + registry: a passing version and the rejected `dummy` run, 60 s
3. (1:30) Blocked deploy, approved deploy, then signed call (live version) vs unsigned 403, 60 s
4. (2:30) A ticket with fake personal details through the workflow with Gemini: redacted text sent, validated brief back; the injection ticket held back, 60 s
5. (3:30) Failure handling: unsafe reply blocked, then a Gemini timeout → fallback and the breaker opening, 60 s
6. (4:30) Rollback plan, 30 s

Record while the endpoint is live, then delete it (runbook step 26).