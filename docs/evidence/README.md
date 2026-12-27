# Evidence checklist

Save screenshots and logs in this folder as you go: resources get deleted at the end.
Link each item from the README or the demo video description.

## A. Model deployment and inference (50)

| Criterion | Marks | Evidence to capture | File |
|---|---|---|---|
| Automated cloud ML pipeline | 10 | Pipeline graph in Studio (all steps green); Train workflow run log | `a1-pipeline-graph.png`, `a1-train-run.png` |
| Evaluation gate + failure test | 10 | `pytest` output; `local_gate_demo.py` output; cloud run with `dummy` stopped at RejectCandidate | `a2-local-gate.txt`, `a2-cloud-reject.png` |
| Registry, versioning, approval | 10 | Model Registry versions list with statuses; `approve_model.py list` before/after approval | `a3-registry.png`, `a3-approve.txt` |
| Separate CI/CD deployment | 10 | Deploy workflow run; blocked attempt on an unapproved ARN (exit 3) | `a4-deploy-run.png`, `a4-blocked.png` |
| Authenticated inference + verification | 7 | `invoke_endpoint.py` (signed, live version); `unsigned_request.sh` (403) | `a5-signed.txt`, `a5-unsigned.txt` |
| Rollback strategy | 3 | Decision note section + runbook | `docs/DECISIONS.md` |

## B. Foundation model integration (40)

| Criterion | Marks | Evidence | File |
|---|---|---|---|
| Managed FM integration + relevance | 10 | `app.triage ... --llm bedrock` on a real ticket | `b1-bedrock-brief.txt` |
| Output validation | 8 | `fake:bad_then_ok` and `fake:bad_json`; `tests/test_briefing.py` | `b2-validation.txt` |
| Sensitive data protection | 8 | `inject_pii.py` recall table (regex, then `--presidio`); `--show-redacted` output; `scan_pii.py` on the dataset; guardrail config | `b3-pii-eval.txt`, `b3-redaction.txt` |
| Output safety + guardrails | 8 | `fake:unsafe` blocked; real guardrail intervention (prompt attack) | `b4-unsafe-blocked.txt` |
| Dependency failure handling | 6 | Real timeout/invalid model ID, breaker opening, endpoint down | `b5-failures.txt` |

## C. Documentation (10)

| Criterion | Marks | Evidence |
|---|---|---|
| Architecture diagram | 3 | `docs/architecture.md` (+ exported PNGs) |
| Repo, config, instructions | 3 | README, `.env.example`, workflows, infra |
| Demo + evidence | 4 | Video (5 min max) + this folder |

## Suggested 5-minute demo

1. (0:00) Problem and architecture diagram, 30 s
2. (0:30) Pipeline graph + registry: a passing version and a rejected `dummy` run, 60 s
3. (1:30) Deploy workflow run, then signed call (live version) vs unsigned 403, 60 s
4. (2:30) Real ticket through the workflow with Bedrock: redacted text sent, validated brief back, 60 s
5. (3:30) Failure handling: unsafe output blocked, then Bedrock timeout leading to fallback and breaker, 60 s
6. (4:30) Rollback plan in one slide, 30 s
