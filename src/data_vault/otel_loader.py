"""OpenTelemetry & MLflow 3.x trace parser for Data Vault 2.0 audit loading.

Transforms raw agent execution traces (including foundation model invocations,
prompt versions, and MCP tool calls) into deterministic, insert-only Data Vault
2.0 Hub, Link, and Satellite records with cryptographic payload digests.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from src.data_vault.hash_utils import generate_hash_diff, generate_hash_key


def digest_payload(raw_payload: str | None) -> str:
    """Return uppercase SHA-256 digest of a raw prompt, response, or tool payload."""
    normalized = "" if raw_payload is None else raw_payload
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest().upper()


class MCPToolCallEvent(BaseModel):
    """Schema representing a single Model Context Protocol (MCP) span in a trace."""

    otel_span_id: str = Field(..., min_length=1)
    mcp_tool_fqn: str = Field(..., min_length=1)
    tool_mutation_mode: str = Field(..., pattern="^(READ_ONLY|STATE_MUTATING)$")
    hitl_approval_token: str | None = None
    tool_args_raw: str = ""
    tool_output_raw: str = ""
    invocation_status: str = Field(
        default="SUCCESS",
        pattern="^(SUCCESS|DENIED_BY_POLICY|TIMEOUT|ERROR)$",
    )


class AgentExecutionTrace(BaseModel):
    """Schema representing an end-to-end OpenTelemetry agent execution trace."""

    otel_trace_id: str = Field(..., min_length=1)
    agent_system_id: str = Field(..., min_length=1)
    prompt_uc_uri_version: str = Field(..., min_length=1)
    foundation_model_endpoint: str = Field(..., min_length=1)
    rendered_prompt_raw: str
    final_response_raw: str
    input_tokens: int = Field(..., ge=0)
    output_tokens: int = Field(..., ge=0)
    latency_ms: int = Field(..., ge=0)
    trace_status: str = Field(
        default="OK",
        pattern="^(OK|ERROR|GUARDRAIL_BLOCKED)$",
    )
    record_source: str = "MLFLOW_OTEL"
    load_ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    mcp_tool_calls: list[MCPToolCallEvent] = Field(default_factory=list)


@dataclass
class DV2LoadBatch:
    """Container holding insert-only Data Vault 2.0 records derived from a trace."""

    hub_agent_system: list[dict[str, Any]] = field(default_factory=list)
    hub_prompt_version: list[dict[str, Any]] = field(default_factory=list)
    hub_mcp_tool: list[dict[str, Any]] = field(default_factory=list)
    hub_agent_trace: list[dict[str, Any]] = field(default_factory=list)
    lnk_agent_execution: list[dict[str, Any]] = field(default_factory=list)
    lnk_trace_mcp_invocation: list[dict[str, Any]] = field(default_factory=list)
    sat_trace_telemetry: list[dict[str, Any]] = field(default_factory=list)
    sat_mcp_execution_detail: list[dict[str, Any]] = field(default_factory=list)


def transform_trace_to_dv2(trace: AgentExecutionTrace) -> DV2LoadBatch:
    """Convert an AgentExecutionTrace into insert-only Data Vault 2.0 records."""
    load_ts_iso = trace.load_ts.astimezone(UTC).isoformat()

    hk_agent = generate_hash_key(trace.agent_system_id)
    hk_prompt = generate_hash_key(trace.prompt_uc_uri_version)
    hk_trace = generate_hash_key(trace.otel_trace_id)
    hk_exec_link = generate_hash_key(
        trace.otel_trace_id,
        trace.agent_system_id,
        trace.prompt_uc_uri_version,
    )

    prompt_sha256 = digest_payload(trace.rendered_prompt_raw)
    response_sha256 = digest_payload(trace.final_response_raw)

    hd_telemetry = generate_hash_diff(
        [
            trace.foundation_model_endpoint,
            prompt_sha256,
            response_sha256,
            trace.input_tokens,
            trace.output_tokens,
            trace.latency_ms,
            trace.trace_status,
        ]
    )

    batch = DV2LoadBatch(
        hub_agent_system=[
            {
                "hk_agent_system_h": hk_agent,
                "agent_system_id": trace.agent_system_id.strip(),
                "load_ts": load_ts_iso,
                "record_source": trace.record_source,
            }
        ],
        hub_prompt_version=[
            {
                "hk_prompt_version_h": hk_prompt,
                "prompt_uc_uri_version": trace.prompt_uc_uri_version.strip(),
                "load_ts": load_ts_iso,
                "record_source": trace.record_source,
            }
        ],
        hub_agent_trace=[
            {
                "hk_agent_trace_h": hk_trace,
                "otel_trace_id": trace.otel_trace_id.strip(),
                "load_ts": load_ts_iso,
                "record_source": trace.record_source,
            }
        ],
        lnk_agent_execution=[
            {
                "hk_agent_execution_l": hk_exec_link,
                "hk_agent_trace_h": hk_trace,
                "hk_agent_system_h": hk_agent,
                "hk_prompt_version_h": hk_prompt,
                "load_ts": load_ts_iso,
                "record_source": trace.record_source,
            }
        ],
        sat_trace_telemetry=[
            {
                "hk_agent_trace_h": hk_trace,
                "load_ts": load_ts_iso,
                "hd_trace_telemetry": hd_telemetry,
                "foundation_model_endpoint": trace.foundation_model_endpoint,
                "prompt_payload_sha256": prompt_sha256,
                "response_payload_sha256": response_sha256,
                "input_tokens": trace.input_tokens,
                "output_tokens": trace.output_tokens,
                "latency_ms": trace.latency_ms,
                "trace_status": trace.trace_status,
                "record_source": trace.record_source,
            }
        ],
    )

    seen_tools: set[str] = set()
    for tool_call in trace.mcp_tool_calls:
        hk_tool = generate_hash_key(tool_call.mcp_tool_fqn)
        hk_mcp_link = generate_hash_key(
            trace.otel_trace_id,
            tool_call.mcp_tool_fqn,
            tool_call.otel_span_id,
        )

        if hk_tool not in seen_tools:
            seen_tools.add(hk_tool)
            batch.hub_mcp_tool.append(
                {
                    "hk_mcp_tool_h": hk_tool,
                    "mcp_tool_fqn": tool_call.mcp_tool_fqn.strip(),
                    "load_ts": load_ts_iso,
                    "record_source": trace.record_source,
                }
            )

        hitl_sha256 = (
            digest_payload(tool_call.hitl_approval_token)
            if tool_call.hitl_approval_token is not None
            else None
        )
        args_sha256 = digest_payload(tool_call.tool_args_raw)
        output_sha256 = digest_payload(tool_call.tool_output_raw)

        hd_mcp = generate_hash_diff(
            [
                tool_call.tool_mutation_mode,
                hitl_sha256,
                args_sha256,
                output_sha256,
                tool_call.invocation_status,
            ]
        )

        batch.lnk_trace_mcp_invocation.append(
            {
                "hk_trace_mcp_invocation_l": hk_mcp_link,
                "hk_agent_trace_h": hk_trace,
                "hk_mcp_tool_h": hk_tool,
                "otel_span_id": tool_call.otel_span_id.strip(),
                "load_ts": load_ts_iso,
                "record_source": trace.record_source,
            }
        )

        batch.sat_mcp_execution_detail.append(
            {
                "hk_trace_mcp_invocation_l": hk_mcp_link,
                "load_ts": load_ts_iso,
                "hd_mcp_execution_detail": hd_mcp,
                "tool_mutation_mode": tool_call.tool_mutation_mode,
                "hitl_approval_token_sha256": hitl_sha256,
                "tool_args_sha256": args_sha256,
                "tool_output_sha256": output_sha256,
                "invocation_status": tool_call.invocation_status,
                "record_source": trace.record_source,
            }
        )

    return batch
