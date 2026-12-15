"""High-level WorkflowService coordinating intake, guardrails, LangGraph, and HITL resume."""

import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from sales_ops.adapters.registry import AdapterRegistry
from sales_ops.config.credentials import CredentialProvider, EnvTenantCredentialProvider
from sales_ops.config.settings import AppSettings
from sales_ops.config.tenant import TenantConfigRegistry
from sales_ops.db.engine import create_db_engine, create_session_factory, init_db
from sales_ops.db.models import WorkflowRun
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.kill_switch import assert_not_killed
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.guardrails.rate_limit import RateLimiter, SlidingWindowRateLimiter
from sales_ops.orchestrator.graph import GraphDependencies, build_sales_ops_graph
from sales_ops.schemas.approval import (
    ApprovalDecision,
    ApprovalSummary,
    AuditLogEntry,
    RunDetailResponse,
    TriggerRunResponse,
)
from sales_ops.schemas.crm import CRMSyncResult
from sales_ops.schemas.lead import InboundLeadEvent, QualificationResult


class WorkflowService:
    """Facade managing database, guardrails, LangGraph execution, and HITL resume."""

    def __init__(
        self,
        *,
        settings: AppSettings,
        tenant_registry: TenantConfigRegistry,
        repo: SalesOpsRepository,
        adapter_registry: AdapterRegistry,
        rate_limiter: RateLimiter,
        checkpointer: BaseCheckpointSaver[Any],
        sqlite_conn: sqlite3.Connection | None = None,
    ) -> None:
        self.settings = settings
        self.tenant_registry = tenant_registry
        self.repo = repo
        self.adapter_registry = adapter_registry
        self.rate_limiter = rate_limiter
        self._checkpointer = checkpointer
        self._sqlite_conn = sqlite_conn
        self._graph = build_sales_ops_graph(
            checkpointer=checkpointer,
            deps=GraphDependencies(
                settings=settings,
                tenant_registry=tenant_registry,
                repo=repo,
                adapter_registry=adapter_registry,
            ),
        )

    @classmethod
    def from_settings(
        cls,
        settings: AppSettings | None = None,
        *,
        use_memory_checkpointer: bool = False,
        credentials: CredentialProvider | None = None,
    ) -> "WorkflowService":
        """Build a ready-to-run WorkflowService from AppSettings."""
        cfg = settings or AppSettings()
        engine = create_db_engine(cfg.database_url)
        init_db(engine)
        repo = SalesOpsRepository(create_session_factory(engine))
        tenant_registry = TenantConfigRegistry(cfg.tenant_config_dir)
        cred_provider = credentials or EnvTenantCredentialProvider(
            allow_fallback=cfg.allow_fallback_global_credentials
        )
        adapter_registry = AdapterRegistry(settings=cfg, credentials=cred_provider)
        rate_limiter = SlidingWindowRateLimiter()

        sqlite_conn: sqlite3.Connection | None = None
        if use_memory_checkpointer or cfg.checkpointer_db_path == ":memory:":
            checkpointer: BaseCheckpointSaver[Any] = MemorySaver()
        else:
            db_path = Path(cfg.checkpointer_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            sqlite_conn = sqlite3.connect(str(db_path), check_same_thread=False)
            saver = SqliteSaver(sqlite_conn)
            saver.setup()
            checkpointer = saver

        return cls(
            settings=cfg,
            tenant_registry=tenant_registry,
            repo=repo,
            adapter_registry=adapter_registry,
            rate_limiter=rate_limiter,
            checkpointer=checkpointer,
            sqlite_conn=sqlite_conn,
        )

    def close(self) -> None:
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
            self._sqlite_conn = None

    def trigger_lead_workflow(
        self,
        *,
        tenant_id: str,
        lead_event: InboundLeadEvent,
        idempotency_key: str,
        dry_run_override: bool | None = None,
    ) -> TriggerRunResponse:
        """Start (or idempotently replay) the qualification & CRM sync workflow."""
        tenant = self.tenant_registry.get(tenant_id)
        assert_not_killed(self.settings, tenant)
        self.rate_limiter.check(tenant_id, tenant.guardrails.rate_limit_per_minute)

        existing = self.repo.get_run_by_idempotency_key(
            tenant_id=tenant_id, idempotency_key=idempotency_key
        )
        if existing is not None:
            approval = self.repo.get_approval_for_run(tenant_id=tenant_id, run_id=existing.id)
            return self._to_trigger_response(
                run=existing,
                approval_id=approval.id if approval else None,
                approval_reason=approval.reason if approval else None,
                idempotent_replay=True,
            )

        dry_run = (
            dry_run_override
            if dry_run_override is not None
            else (self.settings.default_dry_run or tenant.guardrails.dry_run)
        )

        lead_record = self.repo.create_lead(
            tenant_id=tenant_id,
            email=lead_event.email,
            full_name=lead_event.full_name,
            company=lead_event.company,
            domain=lead_event.domain,
            source=lead_event.source.value,
            external_id=lead_event.external_id,
            raw_payload=sanitize_pii(
                lead_event.model_dump(mode="json"),
                enabled=tenant.guardrails.redact_pii_in_audit,
            ),
        )
        run = self.repo.create_run(
            tenant_id=tenant_id,
            lead_id=lead_record.id,
            idempotency_key=idempotency_key,
            dry_run=dry_run,
        )

        config = {"configurable": {"thread_id": run.thread_id}}
        initial_state = {
            "tenant_id": tenant_id,
            "run_id": run.id,
            "lead_id": lead_record.id,
            "dry_run": dry_run,
            "lead_event": lead_event.model_dump(mode="json"),
            "planned_actions": [],
        }

        try:
            result_state = self._graph.invoke(initial_state, config=config)
        except Exception as exc:
            self.repo.update_run(
                tenant_id=tenant_id,
                run_id=run.id,
                status="failed",
                error_message=str(exc),
            )
            raise

        return self._finalize_after_invoke(
            tenant_id=tenant_id,
            run_id=run.id,
            thread_id=run.thread_id,
            dry_run=dry_run,
            result_state=result_state,
        )

    def resume_approval(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        decision: ApprovalDecision,
    ) -> TriggerRunResponse:
        """Resume a paused HITL workflow run with an explicit approval or rejection."""
        tenant = self.tenant_registry.get(tenant_id)
        assert_not_killed(self.settings, tenant)

        approval = self.repo.get_approval(tenant_id=tenant_id, approval_id=approval_id)
        if approval.status != "pending":
            from sales_ops.db.repository import ApprovalAlreadyResolvedError

            raise ApprovalAlreadyResolvedError(
                f"Approval '{approval_id}' already resolved as '{approval.status}'"
            )

        config = {"configurable": {"thread_id": approval.thread_id}}
        run = self.repo.get_run(tenant_id=tenant_id, run_id=approval.run_id)

        try:
            result_state = self._graph.invoke(
                Command(resume=decision.model_dump(mode="json")),
                config=config,
            )
        except Exception as exc:
            self.repo.update_run(
                tenant_id=tenant_id,
                run_id=run.id,
                status="failed",
                error_message=str(exc),
            )
            raise

        self.repo.resolve_approval(
            tenant_id=tenant_id,
            approval_id=approval_id,
            approved=decision.approved,
            reviewer=decision.reviewer,
            review_note=decision.note,
        )

        return self._finalize_after_invoke(
            tenant_id=tenant_id,
            run_id=run.id,
            thread_id=run.thread_id,
            dry_run=run.dry_run,
            result_state=result_state,
            approval_id=approval.id,
            approval_reason=approval.reason,
        )

    def get_run_detail(self, *, tenant_id: str, run_id: str) -> RunDetailResponse:
        run = self.repo.get_run(tenant_id=tenant_id, run_id=run_id)
        logs = self.repo.list_audit_logs(tenant_id=tenant_id, run_id=run_id)
        return RunDetailResponse(
            run_id=run.id,
            tenant_id=run.tenant_id,
            lead_id=run.lead_id,
            idempotency_key=run.idempotency_key,
            status=run.status,
            dry_run=run.dry_run,
            qualification=(
                QualificationResult.model_validate(run.qualification_json)
                if run.qualification_json
                else None
            ),
            crm_result=(
                CRMSyncResult.model_validate(run.crm_result_json)
                if run.crm_result_json
                else None
            ),
            planned_actions=list(run.planned_actions_json or []),
            error_message=run.error_message,
            created_at=run.created_at,
            updated_at=run.updated_at,
            audit_logs=[
                AuditLogEntry(
                    id=log.id,
                    tenant_id=log.tenant_id,
                    run_id=log.run_id,
                    step_name=log.step_name,
                    action=log.action,
                    actor=log.actor,
                    dry_run=log.dry_run,
                    input_snapshot=dict(log.input_snapshot_json or {}),
                    output_snapshot=dict(log.output_snapshot_json or {}),
                    model_reasoning=log.model_reasoning,
                    status=log.status,
                    created_at=log.created_at,
                )
                for log in logs
            ],
        )

    def list_approvals(
        self, *, tenant_id: str, status: str | None = None
    ) -> list[ApprovalSummary]:
        self.tenant_registry.get(tenant_id)
        items = self.repo.list_approvals(tenant_id=tenant_id, status=status)
        return [
            ApprovalSummary(
                approval_id=item.id,
                tenant_id=item.tenant_id,
                run_id=item.run_id,
                status=item.status,
                reason=item.reason,
                proposed_payload=dict(item.proposed_payload_json or {}),
                reviewer=item.reviewer,
                review_note=item.review_note,
                slack_message_ts=item.slack_message_ts,
                created_at=item.created_at,
                resolved_at=item.resolved_at,
            )
            for item in items
        ]

    def _finalize_after_invoke(
        self,
        *,
        tenant_id: str,
        run_id: str,
        thread_id: str,
        dry_run: bool,
        result_state: dict[str, Any],
        approval_id: str | None = None,
        approval_reason: str | None = None,
    ) -> TriggerRunResponse:
        snapshot = self._graph.get_state({"configurable": {"thread_id": thread_id}})
        is_interrupted = bool(getattr(snapshot, "next", None))

        if is_interrupted:
            approval = self.repo.get_approval_for_run(tenant_id=tenant_id, run_id=run_id)
            updated_run = self.repo.update_run(
                tenant_id=tenant_id,
                run_id=run_id,
                status="awaiting_approval",
                planned_actions_json=result_state.get("planned_actions", []),
            )
            return self._to_trigger_response(
                run=updated_run,
                approval_id=approval.id if approval else approval_id,
                approval_reason=approval.reason if approval else approval_reason,
                idempotent_replay=False,
            )

        final_status = result_state.get("final_status") or ("dry_run" if dry_run else "completed")
        crm_payload = result_state.get("deal_sync") or result_state.get("contact_sync")
        updated_run = self.repo.update_run(
            tenant_id=tenant_id,
            run_id=run_id,
            status=final_status,
            crm_result_json=crm_payload,
            planned_actions_json=result_state.get("planned_actions", []),
        )
        return self._to_trigger_response(
            run=updated_run,
            approval_id=approval_id or result_state.get("approval_id"),
            approval_reason=approval_reason or result_state.get("approval_reason"),
            idempotent_replay=False,
        )

    @staticmethod
    def _to_trigger_response(
        *,
        run: WorkflowRun,
        approval_id: str | None,
        approval_reason: str | None,
        idempotent_replay: bool,
    ) -> TriggerRunResponse:
        return TriggerRunResponse(
            run_id=run.id,
            tenant_id=run.tenant_id,
            lead_id=run.lead_id,
            status=run.status,
            dry_run=run.dry_run,
            idempotent_replay=idempotent_replay,
            approval_id=approval_id,
            approval_reason=approval_reason,
            qualification=(
                QualificationResult.model_validate(run.qualification_json)
                if run.qualification_json
                else None
            ),
            crm_result=(
                CRMSyncResult.model_validate(run.crm_result_json)
                if run.crm_result_json
                else None
            ),
            planned_actions=list(run.planned_actions_json or []),
        )
