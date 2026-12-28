"""
Phase 3 - Gate 2: Runtime MCP HITL Token Verifier.

Acts as the Policy Enforcement Point (PEP) before any MCP tool call executes.
- READ tools are permitted and audited.
- WRITE (mutating) tools for tier_1_high agents require a valid, non-expired
  Human-in-the-Loop (HITL) approval token matching the target tool and args.
- Fails closed on missing, expired, mismatched, or malformed tokens and emits
  a deterministic audit record aligned with mrm_audit_dv2.sat_mcp_execution_detail.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


def sha256_hex(value: str) -> str:
    """Return lowercase SHA-256 hex digest of a UTF-8 string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_json_sha256(payload: dict[str, Any] | str) -> str:
    """Return deterministic SHA-256 hash of a JSON payload or raw string."""
    if isinstance(payload, str):
        return sha256_hex(payload)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return sha256_hex(canonical)


class HITLApprovalToken(BaseModel):
    """Represents a validated HITL approval token issued by a human reviewer."""

    token_id: str = Field(..., min_length=1)
    approver_principal: str = Field(..., min_length=1)
    mcp_tool_fqn: str = Field(..., min_length=1)
    tool_args_sha256: str = Field(..., min_length=64, max_length=64)
    expires_at: datetime


class MCPInvocationRequest(BaseModel):
    """Runtime request payload intercepted prior to MCP tool execution."""

    otel_trace_id: str = Field(..., min_length=1)
    otel_span_id: str = Field(..., min_length=1)
    agent_system_id: str = Field(..., min_length=1)
    mrm_tier: Literal["tier_1_high", "tier_2_medium", "tier_3_low"]
    mcp_tool_fqn: str = Field(..., min_length=1)
    tool_mutation_mode: Literal["READ", "WRITE"]
    tool_args: dict[str, Any] = Field(default_factory=dict)
    hitl_token: HITLApprovalToken | None = None
    record_source: str = "runtime_mcp_guardrail"


class MCPAuditDecision(BaseModel):
    """Decision + Data Vault 2.0 satellite record for sat_mcp_execution_detail."""

    hk_trace_mcp_invocation_l: str
    load_ts: datetime
    hd_mcp_execution_detail: str
    tool_mutation_mode: Literal["READ", "WRITE"]
    hitl_approval_token_sha256: str | None = None
    tool_args_sha256: str
    tool_output_sha256: str
    invocation_status: Literal["ALLOWED", "BLOCKED"]
    reason: str
    record_source: str


def verify_mcp_invocation(
    request: MCPInvocationRequest,
    now_utc: datetime | None = None,
) -> MCPAuditDecision:
    """
    Evaluate an MCP tool invocation request and return a fail-closed audit decision.
    """
    current_time = now_utc or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    tool_args_hash = canonical_json_sha256(request.tool_args)
    link_hk = sha256_hex(
        f"{request.otel_trace_id.strip().upper()}|"
        f"{request.mcp_tool_fqn.strip().upper()}|"
        f"{request.otel_span_id.strip().upper()}"
    )

    requires_hitl = (
        request.tool_mutation_mode == "WRITE"
        and request.mrm_tier == "tier_1_high"
    )

    status: Literal["ALLOWED", "BLOCKED"] = "ALLOWED"
    reason = "Invocation permitted."
    token_sha256: str | None = None

    if request.hitl_token is not None:
        token_sha256 = sha256_hex(request.hitl_token.token_id)

    if requires_hitl:
        if request.hitl_token is None:
            status = "BLOCKED"
            reason = (
                "Fail-closed: tier_1_high WRITE MCP tool requires an explicit "
                "HITL approval token."
            )
        else:
            expires_at = request.hitl_token.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)

            if expires_at <= current_time:
                status = "BLOCKED"
                reason = "Fail-closed: HITL approval token is expired."
            elif (
                request.hitl_token.mcp_tool_fqn.strip().lower()
                != request.mcp_tool_fqn.strip().lower()
            ):
                status = "BLOCKED"
                reason = (
                    "Fail-closed: HITL approval token mcp_tool_fqn does not match "
                    "requested tool."
                )
            elif request.hitl_token.tool_args_sha256 != tool_args_hash:
                status = "BLOCKED"
                reason = (
                    "Fail-closed: HITL approval token tool_args_sha256 does not match "
                    "invocation arguments (parameter tampering or drift detected)."
                )
            else:
                reason = (
                    f"Allowed with valid HITL approval from "
                    f"'{request.hitl_token.approver_principal}'."
                )

    # Pre-execution output hash placeholder (replaced with actual output hash post-exec)
    output_hash = (
        sha256_hex("BLOCKED_BY_GUARDRAIL")
        if status == "BLOCKED"
        else sha256_hex("PENDING_EXECUTION")
    )

    hd_payload = (
        f"{request.tool_mutation_mode}|{token_sha256 or 'NULL'}|"
        f"{tool_args_hash}|{output_hash}|{status}"
    )

    return MCPAuditDecision(
        hk_trace_mcp_invocation_l=link_hk,
        load_ts=current_time,
        hd_mcp_execution_detail=sha256_hex(hd_payload),
        tool_mutation_mode=request.tool_mutation_mode,
        hitl_approval_token_sha256=token_sha256,
        tool_args_sha256=tool_args_hash,
        tool_output_sha256=output_hash,
        invocation_status=status,
        reason=reason,
        record_source=request.record_source,
    )