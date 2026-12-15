"""Deterministic mock LLM client for offline demos, local dev, and CI."""

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel

from sales_ops.llm.observability import ObservabilityTracer, TraceContext
from sales_ops.schemas.lead import (
    NextAction,
    QualificationCriterionScore,
    QualificationResult,
    QualificationTier,
)

T = TypeVar("T", bound=BaseModel)


class MockLLMClient:
    """Deterministic evaluator generating schema-valid QualificationResult outputs."""

    def __init__(self, tracer: ObservabilityTracer | None = None) -> None:
        self._tracer = tracer or ObservabilityTracer(langfuse_enabled=False)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        trace: TraceContext | None = None,
    ) -> T:
        if response_model is not QualificationResult:
            raise NotImplementedError(
                f"MockLLMClient only supports QualificationResult, got {response_model.__name__}"
            )

        context = self._extract_context_json(user_prompt)
        result = self._score_qualification(context)
        validated = response_model.model_validate(result.model_dump())
        self._tracer.record_llm_call(
            trace=trace,
            provider="mock",
            model="mock-deterministic-v1",
            output_summary=validated.model_dump(mode="json"),
        )
        return validated

    @staticmethod
    def _extract_context_json(user_prompt: str) -> dict[str, Any]:
        match = re.search(
            r"```json\s*(\{.*?\})\s*```",
            user_prompt,
            flags=re.DOTALL,
        )
        if not match:
            return {}
        return json.loads(match.group(1))

    def _score_qualification(self, ctx: dict[str, Any]) -> QualificationResult:
        lead = ctx.get("lead", {})
        enriched = ctx.get("enriched", {})
        rubric = ctx.get("rubric", {})

        framework = rubric.get("framework", "bant")
        min_qualify_score = int(rubric.get("min_qualify_score", 65))
        ideal_industries = [i.lower() for i in rubric.get("ideal_industries", [])]
        min_employees = int(rubric.get("min_employee_count", 50))
        target_titles = [t.lower() for t in rubric.get("target_titles", [])]
        criteria = rubric.get("criteria", [])

        message = (lead.get("message") or "").lower()
        title = (enriched.get("role_title") or lead.get("title") or "").lower()
        industry = (enriched.get("industry") or "").lower()
        employee_count = int(enriched.get("employee_count") or 0)
        est_value = lead.get("estimated_deal_value_usd")

        # Deterministic signal heuristics
        industry_fit = (
            any(ind in industry or industry in ind for ind in ideal_industries)
            if industry
            else False
        )
        size_fit = employee_count >= min_employees
        title_fit = any(t in title for t in target_titles)
        has_budget_signal = any(
            kw in message for kw in ("budget", "approved", "rfp", "contract", "enterprise", "seats")
        ) or (est_value is not None and float(est_value) >= 10000)
        has_urgency = any(
            kw in message
            for kw in ("q1", "q2", "this month", "urgent", "next week", "asap", "evaluating")
        )
        has_pain = any(
            kw in message
            for kw in ("automate", "scale", "bottleneck", "replace", "migrate", "deploy", "pain")
        )
        is_low_intent = any(
            kw in message
            for kw in ("student", "homework", "just browsing", "unsubscribe", "spam", "free tier")
        )
        is_ambiguous = any(
            kw in message for kw in ("unclear", "tbd", "not sure", "maybe later", "exploratory")
        )

        # Calculate a coherent 0..1 multiplier per dimension
        dim_scores: list[QualificationCriterionScore] = []
        total_score = 0
        for crit in criteria:
            name = crit["name"]
            weight = int(crit["weight"])
            lower_name = name.lower()

            if is_low_intent:
                ratio = 0.25
                rationale = f"Low commercial intent detected in inbound message for {name}."
            elif "budget" in lower_name or "economic" in lower_name:
                ratio = 0.92 if has_budget_signal else (0.72 if size_fit else 0.45)
                rationale = (
                    "Strong budget/value signal present."
                    if has_budget_signal
                    else "Budget not explicitly confirmed; inferred from company scale."
                )
            elif "authority" in lower_name or "champion" in lower_name:
                ratio = 0.95 if title_fit else 0.55
                rationale = (
                    f"Title '{enriched.get('role_title', 'Unknown')}' matches target persona."
                    if title_fit
                    else "Title is outside primary decision-maker list."
                )
            elif "need" in lower_name or "pain" in lower_name or "metrics" in lower_name:
                ratio = 0.90 if (has_pain or industry_fit) else 0.55
                rationale = (
                    "Clear operational pain and ICP industry alignment."
                    if (has_pain or industry_fit)
                    else "Moderate pain clarity; further discovery needed."
                )
            elif "timeline" in lower_name or "process" in lower_name or "criteria" in lower_name:
                ratio = 0.88 if has_urgency else 0.60
                rationale = (
                    "Active evaluation timeline indicated."
                    if has_urgency
                    else "Timeline not specified in initial submission."
                )
            else:
                ratio = 0.80 if (industry_fit and size_fit) else 0.50
                rationale = "Evaluated against ICP firmographics and inbound context."

            if is_ambiguous and not is_low_intent:
                ratio = min(ratio, 0.72)

            score = min(weight, max(0, round(weight * ratio)))
            total_score += score
            dim_scores.append(
                QualificationCriterionScore(
                    criterion=name,
                    score=score,
                    max_score=weight,
                    rationale=rationale,
                )
            )

        # Confidence reflects clarity of signals
        if is_low_intent:
            confidence = 0.92
        elif is_ambiguous:
            confidence = 0.58
        elif industry_fit and size_fit and title_fit:
            confidence = 0.90
        elif industry_fit or size_fit:
            confidence = 0.82
        else:
            confidence = 0.65

        if total_score >= 80:
            tier = QualificationTier.HOT
        elif total_score >= min_qualify_score:
            tier = QualificationTier.WARM
        elif total_score >= 40:
            tier = QualificationTier.COLD
        else:
            tier = QualificationTier.DISQUALIFIED

        if is_low_intent or tier == QualificationTier.DISQUALIFIED:
            next_action = NextAction.DISQUALIFY
        elif total_score >= min_qualify_score and confidence < 0.70:
            next_action = NextAction.HUMAN_REVIEW
        elif total_score >= min_qualify_score:
            next_action = NextAction.CREATE_DEAL
        else:
            next_action = NextAction.NURTURE

        inferred_value = est_value
        if inferred_value is None and next_action in (
            NextAction.CREATE_DEAL,
            NextAction.HUMAN_REVIEW,
        ):
            inferred_value = 60000.0 if employee_count >= 250 else 15000.0

        reasons: list[str] = []
        if industry_fit:
            reasons.append(f"Industry '{enriched.get('industry')}' matches target ICP.")
        if size_fit:
            reasons.append(f"Company headcount ({employee_count}) meets minimum ({min_employees}).")
        if title_fit:
            reasons.append(f"Contact title '{enriched.get('role_title')}' is a target buyer.")
        if not reasons:
            reasons.append("Scored purely on inbound inquiry context.")

        risks: list[str] = []
        if not size_fit:
            risks.append(
                f"Employee count ({employee_count}) is below ICP minimum ({min_employees})."
            )
        if is_ambiguous:
            risks.append("Inbound intent or timeline is ambiguous; human review recommended.")
        if is_low_intent:
            risks.append("Message indicates non-commercial or low-intent inquiry.")

        return QualificationResult(
            framework=framework,
            total_score=total_score,
            tier=tier,
            confidence=confidence,
            estimated_deal_value_usd=inferred_value,
            criterion_scores=dim_scores,
            reasons=reasons,
            risks=risks,
            next_action=next_action,
            recommended_owner_note=(
                f"[{framework.upper()} {total_score}/100 | {tier.value.upper()}] "
                + "; ".join(reasons[:2])
            ),
        )
