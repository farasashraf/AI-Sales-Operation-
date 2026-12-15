"""Deterministic LangGraph state machine for Week 1 lead qualification & CRM sync."""

from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from sales_ops.adapters.comms.slack import build_approval_blocks, build_summary_blocks
from sales_ops.adapters.registry import AdapterRegistry
from sales_ops.config.settings import AppSettings
from sales_ops.config.tenant import TenantConfigRegistry
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.kill_switch import assert_not_killed
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.orchestrator.state import SalesOpsState
from sales_ops.schemas.approval import ApprovalDecision
from sales_ops.schemas.crm import CRMSyncResult
from sales_ops.schemas.lead import (
    EnrichedProfile,
    InboundLeadEvent,
    NextAction,
    QualificationResult,
)
from sales_ops.skills.crm_sync import run_create_deal_skill, run_sync_contact_and_note_skill
from sales_ops.skills.enrich import run_enrich_skill
from sales_ops.skills.qualify import run_qualify_skill


@dataclass
class GraphDependencies:
    """Dependencies injected into LangGraph nodes."""

    settings: AppSettings
    tenant_registry: TenantConfigRegistry
    repo: SalesOpsRepository
    adapter_registry: AdapterRegistry


def _evaluate_deal_and_hitl(
    *,
    qualification: QualificationResult,
    lead: InboundLeadEvent,
    min_qualify_score: int,
    deal_threshold_usd: float,
    min_confidence: float,
) -> tuple[bool, bool, str | None]:
    """Return `(should_create_deal, needs_approval, approval_reason)`."""
    should_create = (
        qualification.next_action in (NextAction.CREATE_DEAL, NextAction.HUMAN_REVIEW)
        and qualification.total_score >= min_qualify_score
    )
    if not should_create:
        return False, False, None

    deal_value = qualification.estimated_deal_value_usd or lead.estimated_deal_value_usd or 0.0
    reasons: list[str] = []
    if deal_value >= deal_threshold_usd:
        reasons.append(
            f"Estimated deal value (${deal_value:,.0f}) meets/exceeds HITL threshold "
            f"(${deal_threshold_usd:,.0f})."
        )
    if qualification.confidence < min_confidence:
        reasons.append(
            f"Qualification confidence ({qualification.confidence:.0%}) is below auto-deal "
            f"threshold ({min_confidence:.0%})."
        )
    if qualification.next_action == NextAction.HUMAN_REVIEW and not reasons:
        reasons.append("Qualification model explicitly requested human review.")

    if reasons:
        return True, True, " ".join(reasons)
    return True, False, None


def build_sales_ops_graph(
    *,
    checkpointer: BaseCheckpointSaver[Any],
    deps: GraphDependencies,
) -> Any:
    """Compile the checkpointed LangGraph StateGraph."""

    def enrich_lead_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        adapter = deps.adapter_registry.get_enrichment(tenant.tenant_id)
        profile = run_enrich_skill(
            tenant=tenant,
            run_id=state["run_id"],
            lead_id=state["lead_id"],
            lead=lead,
            enrichment_adapter=adapter,
            repo=deps.repo,
            dry_run=state.get("dry_run", False),
        )
        return {"enriched_profile": profile.model_dump(mode="json")}

    def qualify_lead_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        enriched = EnrichedProfile.model_validate(state["enriched_profile"])
        llm_client = deps.adapter_registry.get_llm(tenant.tenant_id)
        qualification = run_qualify_skill(
            tenant=tenant,
            run_id=state["run_id"],
            lead=lead,
            enriched=enriched,
            llm_client=llm_client,
            repo=deps.repo,
            dry_run=state.get("dry_run", False),
        )
        return {"qualification": qualification.model_dump(mode="json")}

    def sync_contact_and_note_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        enriched = EnrichedProfile.model_validate(state["enriched_profile"])
        qualification = QualificationResult.model_validate(state["qualification"])
        crm_adapter = deps.adapter_registry.get_crm(tenant.tenant_id)

        contact_sync, planned = run_sync_contact_and_note_skill(
            settings=deps.settings,
            tenant=tenant,
            run_id=state["run_id"],
            lead=lead,
            enriched=enriched,
            qualification=qualification,
            crm_adapter=crm_adapter,
            repo=deps.repo,
            dry_run=state.get("dry_run", False),
        )

        _, needs_approval, approval_reason = _evaluate_deal_and_hitl(
            qualification=qualification,
            lead=lead,
            min_qualify_score=tenant.rubric.min_qualify_score,
            deal_threshold_usd=tenant.hitl.require_approval_for_deals_above_usd,
            min_confidence=tenant.hitl.min_confidence_for_auto_deal,
        )
        existing_planned = list(state.get("planned_actions", []))
        return {
            "contact_sync": contact_sync.model_dump(mode="json"),
            "needs_approval": needs_approval,
            "approval_reason": approval_reason,
            "planned_actions": [*existing_planned, *planned],
        }

    def route_after_contact_sync(state: SalesOpsState) -> str:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        qualification = QualificationResult.model_validate(state["qualification"])
        should_create, needs_approval, _ = _evaluate_deal_and_hitl(
            qualification=qualification,
            lead=lead,
            min_qualify_score=tenant.rubric.min_qualify_score,
            deal_threshold_usd=tenant.hitl.require_approval_for_deals_above_usd,
            min_confidence=tenant.hitl.min_confidence_for_auto_deal,
        )
        if not should_create:
            return "notify_slack_summary"
        if needs_approval:
            return "request_deal_approval"
        return "create_deal"

    def request_deal_approval_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        qualification = QualificationResult.model_validate(state["qualification"])
        reason = state.get("approval_reason") or "Deal requires human approval."
        dry_run = state.get("dry_run", False)
        deal_val = qualification.estimated_deal_value_usd or lead.estimated_deal_value_usd or 0.0

        if dry_run:
            planned = list(state.get("planned_actions", []))
            planned.append(
                {
                    "step": "request_deal_approval",
                    "action": "post_slack_approval_and_interrupt",
                    "channel": tenant.hitl.slack_channel_id,
                    "reason": reason,
                    "estimated_deal_value_usd": deal_val,
                }
            )
            planned.append(
                {
                    "step": "create_deal",
                    "action": "create_deal_pending_approval",
                    "estimated_deal_value_usd": deal_val,
                }
            )
            deps.repo.append_audit_log(
                tenant_id=tenant.tenant_id,
                run_id=state["run_id"],
                step_name="request_deal_approval",
                action="hitl_approval_dry_run",
                dry_run=True,
                input_snapshot={"reason": reason, "estimated_deal_value_usd": deal_val},
                output_snapshot={"would_pause_for_approval": True},
                status="dry_run",
            )
            return {"planned_actions": planned, "final_status": "dry_run"}

        assert_not_killed(deps.settings, tenant)
        thread_id = f"{tenant.tenant_id}:{state['run_id']}"
        proposed_payload = {
            "company": lead.company,
            "contact_email": lead.email,
            "estimated_deal_value_usd": deal_val,
            "qualification_score": qualification.total_score,
            "confidence": qualification.confidence,
        }

        approval, created = deps.repo.get_or_create_approval_for_run(
            tenant_id=tenant.tenant_id,
            run_id=state["run_id"],
            thread_id=thread_id,
            reason=reason,
            proposed_payload=sanitize_pii(
                proposed_payload, enabled=tenant.guardrails.redact_pii_in_audit
            ),
        )

        if created:
            comms = deps.adapter_registry.get_comms(tenant.tenant_id)
            blocks = build_approval_blocks(
                tenant_id=tenant.tenant_id,
                run_id=state["run_id"],
                approval_id=approval.id,
                lead=lead,
                qualification=qualification,
                reason=reason,
            )
            ts = comms.post_approval_request(
                tenant_id=tenant.tenant_id,
                channel_id=tenant.hitl.slack_channel_id,
                run_id=state["run_id"],
                approval_id=approval.id,
                reason=reason,
                blocks=blocks,
                fallback_text=f"Deal approval required for {lead.company}: {reason}",
            )
            deps.repo.set_approval_slack_ts(
                tenant_id=tenant.tenant_id,
                approval_id=approval.id,
                slack_message_ts=ts,
            )
            deps.repo.append_audit_log(
                tenant_id=tenant.tenant_id,
                run_id=state["run_id"],
                step_name="request_deal_approval",
                action="hitl_approval_requested",
                dry_run=False,
                input_snapshot={"reason": reason, "channel": tenant.hitl.slack_channel_id},
                output_snapshot={"approval_id": approval.id, "slack_message_ts": ts},
                status="awaiting_approval",
            )

        decision_payload = interrupt(
            {
                "approval_id": approval.id,
                "run_id": state["run_id"],
                "tenant_id": tenant.tenant_id,
                "reason": reason,
                "estimated_deal_value_usd": deal_val,
            }
        )
        decision = ApprovalDecision.model_validate(decision_payload)
        return {
            "approval_id": approval.id,
            "approval_decision": decision.model_dump(mode="json"),
        }

    def route_after_approval(state: SalesOpsState) -> str:
        if state.get("dry_run", False):
            return "notify_slack_summary"
        decision_dict = state.get("approval_decision") or {}
        if decision_dict.get("approved"):
            return "create_deal"
        return "record_rejection"

    def create_deal_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        enriched = EnrichedProfile.model_validate(state["enriched_profile"])
        qualification = QualificationResult.model_validate(state["qualification"])
        prior_sync = CRMSyncResult.model_validate(state["contact_sync"])
        crm_adapter = deps.adapter_registry.get_crm(tenant.tenant_id)

        decision_dict = state.get("approval_decision") or {}
        override_amount = decision_dict.get("override_deal_amount_usd")

        deal_sync, planned = run_create_deal_skill(
            settings=deps.settings,
            tenant=tenant,
            run_id=state["run_id"],
            lead=lead,
            enriched=enriched,
            qualification=qualification,
            prior_sync=prior_sync,
            crm_adapter=crm_adapter,
            repo=deps.repo,
            dry_run=state.get("dry_run", False),
            override_amount_usd=override_amount,
        )
        existing_planned = list(state.get("planned_actions", []))
        return {
            "deal_sync": deal_sync.model_dump(mode="json"),
            "contact_sync": deal_sync.model_dump(mode="json"),
            "planned_actions": [*existing_planned, *planned],
            "final_status": "dry_run" if state.get("dry_run", False) else "completed",
        }

    def record_rejection_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        decision = ApprovalDecision.model_validate(state["approval_decision"])
        deps.repo.append_audit_log(
            tenant_id=tenant.tenant_id,
            run_id=state["run_id"],
            step_name="record_rejection",
            action="deal_rejected",
            actor=decision.reviewer,
            dry_run=state.get("dry_run", False),
            input_snapshot={"approval_id": state.get("approval_id")},
            output_snapshot={"approved": False, "note": decision.note},
            status="rejected",
        )
        return {"final_status": "rejected"}

    def notify_slack_summary_node(state: SalesOpsState) -> dict[str, Any]:
        tenant = deps.tenant_registry.get(state["tenant_id"])
        lead = InboundLeadEvent.model_validate(state["lead_event"])
        qualification = QualificationResult.model_validate(state["qualification"])
        crm_raw = state.get("deal_sync") or state.get("contact_sync")
        crm_result = CRMSyncResult.model_validate(crm_raw) if crm_raw else None
        dry_run = state.get("dry_run", False)
        final_status = state.get("final_status") or ("dry_run" if dry_run else "completed")

        if dry_run:
            planned = list(state.get("planned_actions", []))
            planned.append(
                {
                    "step": "notify_slack_summary",
                    "action": "post_summary",
                    "channel": tenant.hitl.slack_channel_id,
                    "final_status": final_status,
                }
            )
            deps.repo.append_audit_log(
                tenant_id=tenant.tenant_id,
                run_id=state["run_id"],
                step_name="notify_slack_summary",
                action="slack_summary_dry_run",
                dry_run=True,
                input_snapshot={"channel": tenant.hitl.slack_channel_id},
                output_snapshot={"planned": True},
                status="dry_run",
            )
            return {"planned_actions": planned, "final_status": "dry_run"}

        assert_not_killed(deps.settings, tenant)
        comms = deps.adapter_registry.get_comms(tenant.tenant_id)
        blocks = build_summary_blocks(
            tenant_id=tenant.tenant_id,
            run_id=state["run_id"],
            lead=lead,
            qualification=qualification,
            crm_result=crm_result,
            final_status=final_status,
        )
        ts = comms.post_summary(
            tenant_id=tenant.tenant_id,
            channel_id=tenant.hitl.slack_channel_id,
            run_id=state["run_id"],
            blocks=blocks,
            fallback_text=f"Lead processed: {lead.company} [{final_status}]",
        )
        deps.repo.append_audit_log(
            tenant_id=tenant.tenant_id,
            run_id=state["run_id"],
            step_name="notify_slack_summary",
            action="slack_summary_posted",
            dry_run=False,
            input_snapshot={"channel": tenant.hitl.slack_channel_id},
            output_snapshot={"slack_message_ts": ts},
            status="ok",
        )
        return {"slack_summary_ts": ts, "final_status": final_status}

    builder = StateGraph(SalesOpsState)
    builder.add_node("enrich_lead", enrich_lead_node)
    builder.add_node("qualify_lead", qualify_lead_node)
    builder.add_node("sync_contact_and_note", sync_contact_and_note_node)
    builder.add_node("request_deal_approval", request_deal_approval_node)
    builder.add_node("create_deal", create_deal_node)
    builder.add_node("record_rejection", record_rejection_node)
    builder.add_node("notify_slack_summary", notify_slack_summary_node)

    builder.add_edge(START, "enrich_lead")
    builder.add_edge("enrich_lead", "qualify_lead")
    builder.add_edge("qualify_lead", "sync_contact_and_note")
    builder.add_conditional_edges(
        "sync_contact_and_note",
        route_after_contact_sync,
        {
            "request_deal_approval": "request_deal_approval",
            "create_deal": "create_deal",
            "notify_slack_summary": "notify_slack_summary",
        },
    )
    builder.add_conditional_edges(
        "request_deal_approval",
        route_after_approval,
        {
            "create_deal": "create_deal",
            "record_rejection": "record_rejection",
            "notify_slack_summary": "notify_slack_summary",
        },
    )
    builder.add_edge("create_deal", "notify_slack_summary")
    builder.add_edge("record_rejection", "notify_slack_summary")
    builder.add_edge("notify_slack_summary", END)

    return builder.compile(checkpointer=checkpointer)
