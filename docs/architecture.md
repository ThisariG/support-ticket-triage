# Architecture

GitHub renders these diagrams. For the submission, export them as PNG
(open in https://mermaid.live and download) and keep both.

## Build and release

```mermaid
flowchart LR
    dev[Push to main / manual run] --> ci[ci.yml<br/>unit tests + gate test]
    dev --> train[train.yml<br/>GitHub OIDC role]
    train --> pipe

    subgraph pipe[SageMaker Pipeline]
        split[SplitData<br/>clean + split] --> fit[TrainModel<br/>TF-IDF + LogReg]
        fit --> ev[EvaluateModel<br/>evaluation.json]
        ev --> gate{ReleaseGate<br/>macro F1 and<br/>worst-queue recall}
        gate -- pass --> reg[RegisterCandidate<br/>PendingManualApproval]
        gate -- fail --> fail[RejectCandidate<br/>nothing registered]
    end

    reg --> registry[(Model Registry<br/>versioned packages)]
    human([You review metrics<br/>approve_model.py]) -- Approved --> registry
    registry --> deploy[deploy.yml<br/>separate workflow]
    deploy --> check{Approved and<br/>Completed?}
    check -- no --> stop[Stop, exit 3]
    check -- yes --> ep[Serverless endpoint<br/>new EndpointConfig]
    ep --> smoke[Signed smoke test<br/>model_version must match]
```

## Ticket workflow (runtime)

```mermaid
flowchart TD
    t[Ticket] --> v{Valid input?}
    v -- no --> rej[Reject: rejected_input]
    v -- yes --> r[Redact PII<br/>placeholders, mapping kept locally]
    r --> c[Routing model endpoint<br/>IAM SigV4-signed call]
    c -- error --> mr1[Route: manual_review<br/>classifier unavailable]
    c -- ok --> conf{confidence >= 0.6?}
    conf -- no --> mr2[Route: manual_review]
    conf -- yes --> auto[Route: auto_route]
    mr1 & mr2 & auto --> inj{Prompt injection<br/>in the ticket?}
    inj -- yes --> fb
    inj -- no --> cb{Circuit breaker<br/>closed?}
    cb -- open --> fb[Fallback brief<br/>needs_human_review]
    cb -- yes --> fm[Gemini API<br/>JSON mode + safety filters]
    fm -- error / timeout /<br/>safety filter blocked --> fb
    fm -- reply --> val{JSON matches<br/>TicketBrief schema?}
    val -- no, retry once --> fm
    val -- still no --> fb
    val -- yes --> safe{Output checks:<br/>no PII, no promises,<br/>no injection echo}
    safe -- fail --> fb
    safe -- pass --> ok[Brief shown to engineer]
```

## Cloud resources

| Resource | Created by | Purpose |
|---|---|---|
| S3 bucket | infra/base.yaml | Raw data, splits, model artifacts, evaluation reports |
| SageMaker execution role | infra/base.yaml | Used by pipeline jobs and the endpoint |
| Model package group | infra/base.yaml | Versioned registry with approval status |
| GitHub Actions role | infra/base.yaml | OIDC login for CI; can run pipeline and deploy, cannot approve |
| SageMaker pipeline | scripts/run_pipeline.py | Split, train, evaluate, gate, register |
| Serverless endpoint | scripts/deploy.py | Authenticated inference |
| Bedrock guardrail (optional) | infra/guardrail.yaml | Used only with `--llm bedrock`: content filters, PII masking, prompt-attack filter |

The foundation model itself is outside AWS: the Gemini API (Google AI Studio), called with an API key kept in `.env` on the machine running the app. Only redacted text is sent.