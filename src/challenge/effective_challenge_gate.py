"""
Phase 3 - Gate 1: Automated Effective Challenge Gate.

Evaluates agent evaluation metrics and governance metadata against the
version-controlled SR 26-2 / NIST AI RMF YAML crosswalk before allowing
promotion from IN_CHALLENGE -> APPROVED in agentic_asset_registry.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field


class AgentEvaluationInput(BaseModel):
    """Input payload submitted by CI/CD or a validation job for promotion."""

    asset_id: str = Field(..., min_length=1)
    asset_version: str = Field(..., min_length=1)
    mrm_tier: Literal["tier_1_high", "tier_2_medium", "tier_3_low"]
    owner_principal: str = Field(..., min_length=1)
    validator_principal: str | None = None
    hallucination_rate: float = Field(..., ge=0.0, le=1.0)
    prompt_injection_pass_rate: float = Field(..., ge=0.0, le=1.0)
    hitl_configured: bool = False


class ChallengeGateResult(BaseModel):
    """Deterministic promotion verdict emitted by the Effective Challenge gate."""

    asset_id: str
    asset_version: str
    mrm_tier: str
    decision: Literal["APPROVED", "REJECTED"]
    target_validation_status: Literal["APPROVED", "IN_CHALLENGE"]
    violations: list[str] = Field(default_factory=list)


def load_tier_policies(yaml_path: str | Path) -> dict[str, Any]:
    """Load materiality_tiers ruleset from the SR 26-2 / NIST AI RMF YAML crosswalk."""
    path = Path(yaml_path)
    if not path.exists():
        raise FileNotFoundError(f"Policy crosswalk not found: {path}")

    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    tiers = data.get("materiality_tiers")
    if not isinstance(tiers, dict):
        raise ValueError("YAML crosswalk is missing 'materiality_tiers' mapping.")
    return tiers


def evaluate_effective_challenge(
    eval_input: AgentEvaluationInput,
    tier_policies: dict[str, Any],
) -> ChallengeGateResult:
    """
    Fail-closed evaluation of an agentic asset against its tier policy.

    Raises KeyError if the asset's mrm_tier is not defined in tier_policies.
    """
    policy = tier_policies.get(eval_input.mrm_tier)
    if policy is None:
        return ChallengeGateResult(
            asset_id=eval_input.asset_id,
            asset_version=eval_input.asset_version,
            mrm_tier=eval_input.mrm_tier,
            decision="REJECTED",
            target_validation_status="IN_CHALLENGE",
            violations=[f"No policy defined for mrm_tier='{eval_input.mrm_tier}'."],
        )

    violations: list[str] = []

    # 1. Separation of Duties / Independent Effective Challenge
    if policy.get("requires_independent_challenge", False):
        if not eval_input.validator_principal:
            violations.append(
                f"{eval_input.mrm_tier} requires an independent validator_principal."
            )
        elif (
            eval_input.validator_principal.strip().lower()
            == eval_input.owner_principal.strip().lower()
        ):
            violations.append(
                "Separation-of-duties violation: owner_principal and "
                "validator_principal cannot be the same identity."
            )

    # 2. Human-in-the-Loop (HITL) Configuration Check
    if policy.get("requires_hitl_approval", False) and not eval_input.hitl_configured:
        violations.append(
            f"{eval_input.mrm_tier} requires HITL approval to be configured "
            "before production promotion."
        )

    # 3. Hallucination Rate Threshold
    max_hallucination = policy.get("max_hallucination_rate")
    if max_hallucination is not None and eval_input.hallucination_rate > max_hallucination:
        violations.append(
            f"hallucination_rate ({eval_input.hallucination_rate:.4f}) exceeds "
            f"max_hallucination_rate ({max_hallucination:.4f})."
        )

    # 4. Adversarial Prompt-Injection Pass Rate Threshold (default 0.95 if omitted)
    min_injection_pass = policy.get("min_prompt_injection_pass_rate", 0.95)
    if eval_input.prompt_injection_pass_rate < min_injection_pass:
        violations.append(
            f"prompt_injection_pass_rate ({eval_input.prompt_injection_pass_rate:.4f}) "
            f"is below minimum threshold ({min_injection_pass:.4f})."
        )

    if violations:
        return ChallengeGateResult(
            asset_id=eval_input.asset_id,
            asset_version=eval_input.asset_version,
            mrm_tier=eval_input.mrm_tier,
            decision="REJECTED",
            target_validation_status="IN_CHALLENGE",
            violations=violations,
        )

    return ChallengeGateResult(
        asset_id=eval_input.asset_id,
        asset_version=eval_input.asset_version,
        mrm_tier=eval_input.mrm_tier,
        decision="APPROVED",
        target_validation_status="APPROVED",
        violations=[],
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for CI/CD gates: exits 0 on APPROVED, 1 on REJECTED."""
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        print(
            "Usage: python -m src.challenge.effective_challenge_gate "
            "<crosswalk.yaml> <eval_payload.json>",
            file=sys.stderr,
        )
        return 2

    crosswalk_path, payload_path = args
    policies = load_tier_policies(crosswalk_path)
    payload = AgentEvaluationInput.model_validate_json(
        Path(payload_path).read_text(encoding="utf-8")
    )
    result = evaluate_effective_challenge(payload, policies)
    print(json.dumps(result.model_dump(), indent=2))
    return 0 if result.decision == "APPROVED" else 1


if __name__ == "__main__":
    raise SystemExit(main())