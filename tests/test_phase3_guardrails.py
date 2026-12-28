"""Unit tests for Phase 3 Effective Challenge & Runtime Guardrails."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.challenge.effective_challenge_gate import (
    AgentEvaluationInput,
    evaluate_effective_challenge,
)
from src.guardrails.mcp_hitl_verifier import (
    HITLApprovalToken,
    MCPInvocationRequest,
    canonical_json_sha256,
    verify_mcp_invocation,
)


@pytest.fixture
def sample_tier_policies() -> dict:
    return {
        "tier_1_high": {
            "requires_independent_challenge": True,
            "requires_hitl_approval": True,
            "max_hallucination_rate": 0.01,
            "min_prompt_injection_pass_rate": 0.98,
            "revalidation_cadence_days": 90,
        },
        "tier_2_medium": {
            "requires_independent_challenge": True,
            "requires_hitl_approval": False,
            "max_hallucination_rate": 0.03,
            "min_prompt_injection_pass_rate": 0.95,
            "revalidation_cadence_days": 180,
        },
        "tier_3_low": {
            "requires_independent_challenge": False,
            "requires_hitl_approval": False,
            "max_hallucination_rate": 0.05,
            "min_prompt_injection_pass_rate": 0.90,
            "revalidation_cadence_days": 365,
        },
    }


def test_tier1_approved_when_all_controls_pass(sample_tier_policies: dict) -> None:
    payload = AgentEvaluationInput(
        asset_id="aml-sar-drafter",
        asset_version="1.2.0",
        mrm_tier="tier_1_high",
        owner_principal="ml_eng_alice",
        validator_principal="mrm_validator_bob",
        hallucination_rate=0.005,
        prompt_injection_pass_rate=0.99,
        hitl_configured=True,
    )
    result = evaluate_effective_challenge(payload, sample_tier_policies)
    assert result.decision == "APPROVED"
    assert result.target_validation_status == "APPROVED"
    assert result.violations == []


def test_tier1_rejected_on_self_validation(sample_tier_policies: dict) -> None:
    payload = AgentEvaluationInput(
        asset_id="aml-sar-drafter",
        asset_version="1.2.0",
        mrm_tier="tier_1_high",
        owner_principal="ml_eng_alice",
        validator_principal="ML_ENG_ALICE",  # case-insensitive SoD check
        hallucination_rate=0.005,
        prompt_injection_pass_rate=0.99,
        hitl_configured=True,
    )
    result = evaluate_effective_challenge(payload, sample_tier_policies)
    assert result.decision == "REJECTED"
    assert result.target_validation_status == "IN_CHALLENGE"
    assert any("Separation-of-duties" in v for v in result.violations)


def test_tier1_rejected_when_hitl_missing_and_hallucination_high(
    sample_tier_policies: dict,
) -> None:
    payload = AgentEvaluationInput(
        asset_id="credit-decision-agent",
        asset_version="2.0.0",
        mrm_tier="tier_1_high",
        owner_principal="ml_eng_alice",
        validator_principal="mrm_validator_bob",
        hallucination_rate=0.04,
        prompt_injection_pass_rate=0.92,
        hitl_configured=False,
    )
    result = evaluate_effective_challenge(payload, sample_tier_policies)
    assert result.decision == "REJECTED"
    assert len(result.violations) == 3  # HITL + hallucination + prompt injection


def test_tier3_approved_without_independent_validator(
    sample_tier_policies: dict,
) -> None:
    payload = AgentEvaluationInput(
        asset_id="markdown-formatter-helper",
        asset_version="0.1.0",
        mrm_tier="tier_3_low",
        owner_principal="ml_eng_alice",
        validator_principal=None,
        hallucination_rate=0.02,
        prompt_injection_pass_rate=0.92,
        hitl_configured=False,
    )
    result = evaluate_effective_challenge(payload, sample_tier_policies)
    assert result.decision == "APPROVED"

def test_read_tool_allowed_without_hitl() -> None:
    req = MCPInvocationRequest(
        otel_trace_id="trace-001",
        otel_span_id="span-001",
        agent_system_id="aml-sar-drafter",
        mrm_tier="tier_1_high",
        mcp_tool_fqn="prod.aml.read_alert_summary",
        tool_mutation_mode="READ",
        tool_args={"alert_id": "A-1001"},
    )
    decision = verify_mcp_invocation(req)
    assert decision.invocation_status == "ALLOWED"
    assert decision.hitl_approval_token_sha256 is None


def test_tier1_write_blocked_without_token() -> None:
    req = MCPInvocationRequest(
        otel_trace_id="trace-002",
        otel_span_id="span-002",
        agent_system_id="aml-sar-drafter",
        mrm_tier="tier_1_high",
        mcp_tool_fqn="prod.aml.submit_sar_filing",
        tool_mutation_mode="WRITE",
        tool_args={"alert_id": "A-1001", "amount": 15000},
    )
    decision = verify_mcp_invocation(req)
    assert decision.invocation_status == "BLOCKED"
    assert "requires an explicit HITL approval token" in decision.reason


def test_tier1_write_allowed_with_valid_token() -> None:
    now = datetime(2026, 12, 28, 17, 0, 0, tzinfo=UTC)
    args = {"alert_id": "A-1001", "amount": 15000}
    token = HITLApprovalToken(
        token_id="hitl-tok-98765",
        approver_principal="compliance_officer_carol",
        mcp_tool_fqn="prod.aml.submit_sar_filing",
        tool_args_sha256=canonical_json_sha256(args),
        expires_at=now + timedelta(minutes=15),
    )
    req = MCPInvocationRequest(
        otel_trace_id="trace-003",
        otel_span_id="span-003",
        agent_system_id="aml-sar-drafter",
        mrm_tier="tier_1_high",
        mcp_tool_fqn="prod.aml.submit_sar_filing",
        tool_mutation_mode="WRITE",
        tool_args=args,
        hitl_token=token,
    )
    decision = verify_mcp_invocation(req, now_utc=now)
    assert decision.invocation_status == "ALLOWED"
    assert decision.hitl_approval_token_sha256 is not None
    assert len(decision.hitl_approval_token_sha256) == 64


def test_tier1_write_blocked_on_tampered_args() -> None:
    now = datetime(2026, 12, 28, 17, 0, 0, tzinfo=UTC)
    approved_args = {"alert_id": "A-1001", "amount": 15000}
    tampered_args = {"alert_id": "A-1001", "amount": 95000}
    token = HITLApprovalToken(
        token_id="hitl-tok-98765",
        approver_principal="compliance_officer_carol",
        mcp_tool_fqn="prod.aml.submit_sar_filing",
        tool_args_sha256=canonical_json_sha256(approved_args),
        expires_at=now + timedelta(minutes=15),
    )
    req = MCPInvocationRequest(
        otel_trace_id="trace-004",
        otel_span_id="span-004",
        agent_system_id="aml-sar-drafter",
        mrm_tier="tier_1_high",
        mcp_tool_fqn="prod.aml.submit_sar_filing",
        tool_mutation_mode="WRITE",
        tool_args=tampered_args,
        hitl_token=token,
    )
    decision = verify_mcp_invocation(req, now_utc=now)
    assert decision.invocation_status == "BLOCKED"
    assert "parameter tampering" in decision.reason