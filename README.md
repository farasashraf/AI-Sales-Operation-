# FDE AI Sales Operations Agent

A deterministic, multi-tenant **AI Sales Operations Agent** built for Forward Deployed Engineer (FDE) client deployments.

Instead of a free-roaming autonomous agent, this system uses **LangGraph** as a checkpointed state machine with **Claude** called inside narrow, schema-validated skill steps. Low-risk CRM writes (Contact upserts & Qualification Notes) run automatically; high-value Deals and low-confidence qualifications pause via `interrupt()` for **Slack human-in-the-loop (HITL)** approval.

## Architecture (Week 1 Vertical Slice + Core Foundation)

```
Inbound Lead (Web Form / CRM Webhook / API)
  └─> Guardrail Gate (Kill Switch, Per-Tenant Rate Limit, Run Idempotency)
       └─> LangGraph StateGraph (Checkpointed Thread)
            1. enrich_lead         (Apollo / Mock EnrichmentAdapter)
            2. qualify_lead        (Claude / Mock LLMClient + Client BANT/MEDDIC YAML Rubric)
            3. sync_contact_note   (Allowlist + Dry-Run + Step Idempotency -> HubSpot Contact & Note)
            4. HITL Gate           (Deal >= threshold OR confidence < threshold -> Slack Block Kit + interrupt())
            5. create_deal         (Allowlist + Step Idempotency -> HubSpot Deal)
            6. notify_slack_summary
```

### Key Features Implemented
- **Multi-Tenant FDE Isolation**: Every database record (`LeadRecord`, `WorkflowRun`, `ApprovalRequest`, `AuditLog`, `StepIdempotency`) is scoped by `tenant_id`. Per-client YAML configs live in `configs/tenants/` (`acme_bant.yaml`, `enterprise_meddic.yaml`), and credentials resolve via `TENANT_<TENANT_ID>_<KEY>` first.
- **Guardrails**:
  - CRM field allowlists (`strip` mode or `strict` rejection)
  - Two-level idempotency (run-level `Idempotency-Key` + step-level `StepIdempotency` cache)
  - Global & per-tenant kill switches (checked on intake and prior to every external mutation)
  - Per-tenant sliding-window rate limiter
  - Configurable PII redaction in audit logs
  - Full `dry_run` mode logging planned actions with zero external mutations
- **MCP Tool Exposure**: `MCPServer` (`src/sales_ops/mcp/server.py`) exposes the same guarded tools for external agent reuse.
- **Week 2–4 Extension Points**: Typed protocols (`CalendarAdapter`, `EmailAdapter`, `TranscriptAdapter`) and skill contracts (`ScheduleSkill`, `FollowUpSkill`, `SummarizeSkill`) ready for Google Calendar scheduling, Gmail follow-ups, and call summarization.

## Quick Start (Zero Docker / Offline Mock Mode)

```powershell
# 1. Install dependencies with uv (Python 3.13)
uv sync --extra dev

# 2. Run the 3-scenario local demo (auto-deal, high-value HITL pause/resume, dry-run)
uv run sales-ops demo

# 3. Run linter & test suite
uv run ruff check src tests
uv run pytest -v
```

## Running the API & MCP Server

```powershell
# Start FastAPI REST + webhook server
uv run sales-ops serve --host 127.0.0.1 --port 8000

# Start MCP stdio server
uv run sales-ops mcp
```

### Key HTTP Endpoints
- `POST /v1/tenants/{tenant_id}/leads` — Trigger lead qualification (`Idempotency-Key` header, optional `?dry_run=true`)
- `POST /v1/tenants/{tenant_id}/approvals/{approval_id}/decision` — Approve/reject paused deal
- `POST /v1/webhooks/slack/interactions` — Slack Block Kit interactive callback (HMAC-SHA256 verified)
- `GET /v1/tenants/{tenant_id}/runs/{run_id}` — Inspect run status & chronological audit trail
- `GET /v1/tenants/{tenant_id}/approvals` — List pending/resolved approvals
- `GET /health` — Health check

## Switching to Live Production Integrations

Copy `.env.example` to `.env` and configure:
- `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/sales_ops`
- `ADAPTER_MODE=live`
- `LLM_MODE=anthropic`
- Per-tenant secrets: `TENANT_<ID>_HUBSPOT_TOKEN`, `TENANT_<ID>_APOLLO_API_KEY`, `TENANT_<ID>_SLACK_BOT_TOKEN`, `TENANT_<ID>_SLACK_SIGNING_SECRET`, and `ANTHROPIC_API_KEY`.
