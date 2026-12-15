"""Run inspection, approval listing, and health check endpoints."""

from fastapi import APIRouter, HTTPException, Query, Request

from sales_ops.config.tenant import TenantNotFoundError
from sales_ops.db.repository import RecordNotFoundError
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalSummary, RunDetailResponse

router = APIRouter(tags=["inspection"])


def _get_service(request: Request) -> WorkflowService:
    return request.app.state.workflow_service


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@router.get("/v1/tenants/{tenant_id}/runs/{run_id}", response_model=RunDetailResponse)
def get_run(tenant_id: str, run_id: str, request: Request) -> RunDetailResponse:
    """Inspect a workflow run and its chronological audit trail."""
    service = _get_service(request)
    try:
        return service.get_run_detail(tenant_id=tenant_id, run_id=run_id)
    except (TenantNotFoundError, RecordNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/v1/tenants/{tenant_id}/approvals", response_model=list[ApprovalSummary])
def list_approvals(
    tenant_id: str,
    request: Request,
    status: str | None = Query(default=None),
) -> list[ApprovalSummary]:
    """List approval requests for a tenant."""
    service = _get_service(request)
    try:
        return service.list_approvals(tenant_id=tenant_id, status=status)
    except TenantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
