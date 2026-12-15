"""Tenant-scoped persistence repository."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from sales_ops.db.models import (
    ApprovalRequest,
    AuditLog,
    LeadRecord,
    StepIdempotency,
    WorkflowRun,
    utc_now,
)


class RecordNotFoundError(KeyError):
    """Raised when a tenant-scoped database record does not exist."""


class ApprovalAlreadyResolvedError(RuntimeError):
    """Raised when attempting to resolve an approval that is no longer pending."""


class SalesOpsRepository:
    """Data access layer enforcing strict `tenant_id` scoping on every operation."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_lead(
        self,
        *,
        tenant_id: str,
        email: str,
        full_name: str,
        company: str,
        domain: str | None,
        source: str,
        external_id: str | None,
        raw_payload: dict[str, Any],
    ) -> LeadRecord:
        with self._session_factory() as session:
            lead = LeadRecord(
                tenant_id=tenant_id,
                email=email,
                full_name=full_name,
                company=company,
                domain=domain,
                source=source,
                external_id=external_id,
                raw_payload_json=raw_payload,
                status="intake",
            )
            session.add(lead)
            session.commit()
            session.refresh(lead)
            return lead

    def update_lead_enrichment(
        self,
        *,
        tenant_id: str,
        lead_id: str,
        enrichment: dict[str, Any],
        status: str = "enriched",
    ) -> LeadRecord:
        with self._session_factory() as session:
            lead = session.scalar(
                select(LeadRecord).where(
                    LeadRecord.tenant_id == tenant_id,
                    LeadRecord.id == lead_id,
                )
            )
            if lead is None:
                raise RecordNotFoundError(f"Lead '{lead_id}' not found for tenant '{tenant_id}'")
            lead.enrichment_json = enrichment
            lead.status = status
            session.commit()
            session.refresh(lead)
            return lead

    def get_run_by_idempotency_key(
        self, *, tenant_id: str, idempotency_key: str
    ) -> WorkflowRun | None:
        with self._session_factory() as session:
            return session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.idempotency_key == idempotency_key,
                )
            )

    def create_run(
        self,
        *,
        tenant_id: str,
        lead_id: str,
        idempotency_key: str,
        dry_run: bool,
        run_id: str | None = None,
    ) -> WorkflowRun:
        with self._session_factory() as session:
            kwargs: dict[str, Any] = {
                "tenant_id": tenant_id,
                "lead_id": lead_id,
                "idempotency_key": idempotency_key,
                "status": "running",
                "dry_run": dry_run,
            }
            if run_id is not None:
                kwargs["id"] = run_id
                kwargs["thread_id"] = f"{tenant_id}:{run_id}"
            else:
                from sales_ops.db.models import new_uuid

                generated_id = new_uuid()
                kwargs["id"] = generated_id
                kwargs["thread_id"] = f"{tenant_id}:{generated_id}"

            run = WorkflowRun(**kwargs)
            session.add(run)
            session.commit()
            session.refresh(run)
            return run

    def get_run(self, *, tenant_id: str, run_id: str) -> WorkflowRun:
        with self._session_factory() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.id == run_id,
                )
            )
            if run is None:
                raise RecordNotFoundError(f"Run '{run_id}' not found for tenant '{tenant_id}'")
            return run

    def update_run(
        self,
        *,
        tenant_id: str,
        run_id: str,
        status: str | None = None,
        qualification_score: int | None = None,
        qualification_tier: str | None = None,
        qualification_confidence: float | None = None,
        next_action: str | None = None,
        qualification_json: dict[str, Any] | None = None,
        crm_result_json: dict[str, Any] | None = None,
        planned_actions_json: list[dict[str, Any]] | None = None,
        error_message: str | None = None,
    ) -> WorkflowRun:
        with self._session_factory() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.id == run_id,
                )
            )
            if run is None:
                raise RecordNotFoundError(f"Run '{run_id}' not found for tenant '{tenant_id}'")
            if status is not None:
                run.status = status
            if qualification_score is not None:
                run.qualification_score = qualification_score
            if qualification_tier is not None:
                run.qualification_tier = qualification_tier
            if qualification_confidence is not None:
                run.qualification_confidence = qualification_confidence
            if next_action is not None:
                run.next_action = next_action
            if qualification_json is not None:
                run.qualification_json = qualification_json
            if crm_result_json is not None:
                run.crm_result_json = crm_result_json
            if planned_actions_json is not None:
                run.planned_actions_json = planned_actions_json
            if error_message is not None:
                run.error_message = error_message
            session.commit()
            session.refresh(run)
            return run

    def get_or_create_approval_for_run(
        self,
        *,
        tenant_id: str,
        run_id: str,
        thread_id: str,
        reason: str,
        proposed_payload: dict[str, Any],
    ) -> tuple[ApprovalRequest, bool]:
        """Idempotently fetch or create the ApprovalRequest for `(tenant_id, run_id)`."""
        with self._session_factory() as session:
            existing = session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.run_id == run_id,
                )
            )
            if existing is not None:
                return existing, False

            approval = ApprovalRequest(
                tenant_id=tenant_id,
                run_id=run_id,
                thread_id=thread_id,
                reason=reason,
                proposed_payload_json=proposed_payload,
                status="pending",
            )
            session.add(approval)
            session.commit()
            session.refresh(approval)
            return approval, True

    def set_approval_slack_ts(
        self, *, tenant_id: str, approval_id: str, slack_message_ts: str
    ) -> ApprovalRequest:
        with self._session_factory() as session:
            approval = session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.id == approval_id,
                )
            )
            if approval is None:
                raise RecordNotFoundError(
                    f"Approval '{approval_id}' not found for tenant '{tenant_id}'"
                )
            approval.slack_message_ts = slack_message_ts
            session.commit()
            session.refresh(approval)
            return approval

    def get_approval(self, *, tenant_id: str, approval_id: str) -> ApprovalRequest:
        with self._session_factory() as session:
            approval = session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.id == approval_id,
                )
            )
            if approval is None:
                raise RecordNotFoundError(
                    f"Approval '{approval_id}' not found for tenant '{tenant_id}'"
                )
            return approval

    def get_approval_for_run(self, *, tenant_id: str, run_id: str) -> ApprovalRequest | None:
        with self._session_factory() as session:
            return session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.run_id == run_id,
                )
            )

    def list_approvals(
        self, *, tenant_id: str, status: str | None = None
    ) -> list[ApprovalRequest]:
        with self._session_factory() as session:
            stmt = select(ApprovalRequest).where(ApprovalRequest.tenant_id == tenant_id)
            if status is not None:
                stmt = stmt.where(ApprovalRequest.status == status)
            stmt = stmt.order_by(ApprovalRequest.created_at.desc())
            return list(session.scalars(stmt).all())

    def resolve_approval(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        approved: bool,
        reviewer: str,
        review_note: str | None = None,
    ) -> ApprovalRequest:
        with self._session_factory() as session:
            approval = session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.id == approval_id,
                )
            )
            if approval is None:
                raise RecordNotFoundError(
                    f"Approval '{approval_id}' not found for tenant '{tenant_id}'"
                )
            if approval.status != "pending":
                raise ApprovalAlreadyResolvedError(
                    f"Approval '{approval_id}' already resolved as '{approval.status}'"
                )
            approval.status = "approved" if approved else "rejected"
            approval.reviewer = reviewer
            approval.review_note = review_note
            approval.resolved_at = utc_now()
            session.commit()
            session.refresh(approval)
            return approval

    def append_audit_log(
        self,
        *,
        tenant_id: str,
        run_id: str,
        step_name: str,
        action: str,
        actor: str = "workflow",
        dry_run: bool = False,
        input_snapshot: dict[str, Any] | None = None,
        output_snapshot: dict[str, Any] | None = None,
        model_reasoning: str | None = None,
        status: str = "ok",
    ) -> AuditLog:
        with self._session_factory() as session:
            entry = AuditLog(
                tenant_id=tenant_id,
                run_id=run_id,
                step_name=step_name,
                action=action,
                actor=actor,
                dry_run=dry_run,
                input_snapshot_json=input_snapshot or {},
                output_snapshot_json=output_snapshot or {},
                model_reasoning=model_reasoning,
                status=status,
            )
            session.add(entry)
            session.commit()
            session.refresh(entry)
            return entry

    def list_audit_logs(self, *, tenant_id: str, run_id: str) -> list[AuditLog]:
        with self._session_factory() as session:
            stmt = (
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id, AuditLog.run_id == run_id)
                .order_by(AuditLog.id.asc())
            )
            return list(session.scalars(stmt).all())

    def get_step_idempotency(
        self, *, tenant_id: str, step_key: str
    ) -> dict[str, Any] | None:
        with self._session_factory() as session:
            record = session.scalar(
                select(StepIdempotency).where(
                    StepIdempotency.tenant_id == tenant_id,
                    StepIdempotency.step_key == step_key,
                )
            )
            return None if record is None else dict(record.result_json)

    def save_step_idempotency(
        self, *, tenant_id: str, step_key: str, result: dict[str, Any]
    ) -> None:
        with self._session_factory() as session:
            existing = session.scalar(
                select(StepIdempotency).where(
                    StepIdempotency.tenant_id == tenant_id,
                    StepIdempotency.step_key == step_key,
                )
            )
            if existing is None:
                session.add(
                    StepIdempotency(
                        tenant_id=tenant_id,
                        step_key=step_key,
                        result_json=result,
                    )
                )
                session.commit()
