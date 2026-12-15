"""Tests for MCPServer tool registration and guarded invocation."""

import json

import pytest

from sales_ops.mcp.server import create_mcp_server
from sales_ops.orchestrator.service import WorkflowService


@pytest.mark.asyncio
async def test_mcp_server_registers_and_executes_guarded_tools(
    workflow_service: WorkflowService,
):
    mcp = create_mcp_server(workflow_service)
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "enrich_lead",
        "qualify_lead",
        "trigger_lead_qualification",
        "resolve_deal_approval",
        "get_run_audit_trail",
    }.issubset(tool_names)

    raw_result = await mcp.call_tool(
        "trigger_lead_qualification",
        {
            "tenant_id": "acme_bant",
            "email": "alex.rivera@fastgrow.io",
            "full_name": "Alex Rivera",
            "company": "FastGrow Software",
            "domain": "fastgrow.io",
            "title": "VP of Revenue Operations",
            "message": "Evaluating automation this month; budget approved.",
            "estimated_deal_value_usd": 16000.0,
            "idempotency_key": "mcp-test-1",
        },
    )
    # mcp.call_tool returns a CallToolResult or list of TextContent depending on version
    text_blocks = raw_result.content if hasattr(raw_result, "content") else raw_result
    payload = json.loads(text_blocks[0].text)
    assert payload["status"] == "completed"
    assert payload["crm_result"]["deal_id"] is not None
