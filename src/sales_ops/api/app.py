"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from sales_ops.api.routes.runs import router as runs_router
from sales_ops.api.routes.webhooks import router as webhooks_router
from sales_ops.config.settings import AppSettings
from sales_ops.orchestrator.service import WorkflowService


def create_app(
    *,
    settings: AppSettings | None = None,
    workflow_service: WorkflowService | None = None,
) -> FastAPI:
    """Create and wire the FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_service = workflow_service is None
        service = workflow_service or WorkflowService.from_settings(settings=settings)
        app.state.workflow_service = service
        try:
            yield
        finally:
            if owns_service:
                service.close()

    app = FastAPI(
        title="FDE AI Sales Operations Agent",
        version="0.1.0",
        description=(
            "Deterministic LangGraph workflow for lead enrichment, BANT/MEDDIC qualification, "
            "guarded HubSpot sync, and Slack HITL approvals."
        ),
        lifespan=lifespan,
    )
    app.include_router(runs_router)
    app.include_router(webhooks_router)
    return app
