"""Unit tests for Phase 2 Data Vault 2.0 hashing and OTel trace loading."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.data_vault.hash_utils import generate_hash_diff, generate_hash_key
from src.data_vault.otel_loader import (
    AgentExecutionTrace,
    MCPToolCallEvent,
    digest_payload,
    transform_trace_to_dv2,
)


def test_hash_key_normalization_and_determinism() -> None:
    """Hub hash keys must be case-insensitive, trimmed, and 64-char SHA-256."""
    hk1 = generate_hash_key("  sar_drafting_agent_v1 ")
    hk2 = generate_hash_key("SAR_DRAFTING_AGENT_V1")
    assert hk1 == hk2
    assert len(hk1) == 64


def test_hash_key_null_sentinel_handling() -> None:
    """None and blank strings must resolve to identical sentinel digests."""
    assert generate_hash_key(None) == generate_hash_key("   ")
    with pytest.raises(ValueError):
        generate_hash_key()


def test_hash_diff_case_sensitivity() -> None:
    """Satellite hash diffs must detect case changes in descriptive attributes."""
    hd_approved = generate_hash_diff(["tier_1_high", 85.0, "APPROVED"])
    hd_draft = generate_hash_diff(["tier_1_high", 85.0, "DRAFT"])
    assert hd_approved != hd_draft
    assert len(hd_approved) == 64


def test_transform_trace_to_dv2_with_mcp_calls() -> None:
    """End-to-end OTel trace with MCP tool calls maps into valid DV 2.0 batch."""
    trace = AgentExecutionTrace(
        otel_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
        agent_system_id="aml_sar_copilot",
        prompt_uc_uri_version="uc://mrm_inventory.prompts.sar_writer@v3",
        foundation_model_endpoint="databricks-meta-llama-3-3-70b-instruct",
        rendered_prompt_raw="Draft SAR narrative for alert #99812.",
        final_response_raw="Suspicious activity summary drafted for compliance review.",
        input_tokens=420,
        output_tokens=185,
        latency_ms=1340,
        load_ts=datetime(2026, 12, 1, 15, 30, 0, tzinfo=UTC),
        mcp_tool_calls=[
            MCPToolCallEvent(
                otel_span_id="00f067aa0ba902b7",
                mcp_tool_fqn="mrm_tools.aml.fetch_customer_kyc",
                tool_mutation_mode="READ_ONLY",
                tool_args_raw='{"customer_id": "CUST-4410"}',
                tool_output_raw='{"risk_rating": "HIGH"}',
            ),
            MCPToolCallEvent(
                otel_span_id="11a067aa0ba902c8",
                mcp_tool_fqn="mrm_tools.aml.stage_sar_filing",
                tool_mutation_mode="STATE_MUTATING",
                hitl_approval_token="hitl-sig-2026-12-01-analyst-07",
                tool_args_raw='{"alert_id": "99812"}',
                tool_output_raw='{"draft_id": "SAR-2026-881"}',
            ),
        ],
    )

    batch = transform_trace_to_dv2(trace)

    assert len(batch.hub_agent_trace) == 1
    assert len(batch.hub_mcp_tool) == 2
    assert len(batch.lnk_trace_mcp_invocation) == 2
    assert len(batch.sat_mcp_execution_detail) == 2
    assert batch.sat_trace_telemetry[0]["prompt_payload_sha256"] == digest_payload(
        "Draft SAR narrative for alert #99812."
    )
    assert batch.sat_mcp_execution_detail[0]["hitl_approval_token_sha256"] is None
    assert batch.sat_mcp_execution_detail[1]["hitl_approval_token_sha256"] is not None
    