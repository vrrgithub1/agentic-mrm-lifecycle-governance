# Effective Challenge & Runtime Guardrails for Agentic AI

***Part 3 of 4: Enforcing SR 26-2 & NIST AI RMF controls with fail-closed CI/CD gates, HITL token verification, and Unity Catalog grants***

**By Venkat Rajadurai** · 7 min read · AI Governance, Data Engineering

---

An immutable audit trail tells you what went wrong after the fact. It does not stop an unvalidated agent from reaching production, and it does not stop a mutating tool call from altering a system of record without human approval.

In **Part 1**, I introduced the operational Registry Control Plane on ***Databricks Unity Catalog***. In **Part 2**, I built the append-only Data Vault 2.0 Immutable Audit Backbone (`mrm_audit_dv2`). Now, in **Part 3**, we shift from *observing* to *enforcing*—putting three deterministic, fail-closed control gates between an agent's code and production execution.

## 1. The Shift from Passive Governance to Active Enforcement

Under banking model risk expectations (**SR 11-7**, **SR 26-2**) and the **NIST AI RMF**, governance cannot rely on slide decks, spreadsheet checklists, or developer goodwill. For agentic AI, active enforcement has to happen at three distinct boundaries:

1. **Before Promotion (CI/CD):** Blocking any agent version that fails evaluation thresholds or lacks independent **Effective Challenge**.
2. **At Runtime (Tool Execution):** Requiring cryptographic, non-expired **Human-in-the-Loop (HITL)** approval before high-risk mutating MCP tools execute.
3. **At the Platform Layer (Unity Catalog):** Restricting runtime identities to `APPROVED` assets only, while locking the audit schema to an append-only writer service principal.

## 2. Gate 1: The Automated Effective Challenge Gate (`effective_challenge_gate.py`)

In banking MRM, *Effective Challenge* requires that the person who builds an agent cannot be the person who validates and approves it for production. Our CI/CD gate enforces that separation of duties alongside policy-as-code thresholds loaded directly from our YAML crosswalk (`sr26_2_nist_ai_rmf_mapping.yaml`).

```Python
def evaluate_effective_challenge(
    eval_input: AgentEvaluationInput,
    tier_policies: dict[str, Any],
) -> ChallengeGateResult:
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

    # 3. Hallucination Rate & Adversarial Prompt-Injection Thresholds
    max_hallucination = policy.get("max_hallucination_rate")
    if max_hallucination is not None and eval_input.hallucination_rate > max_hallucination:
        violations.append(
            f"hallucination_rate ({eval_input.hallucination_rate:.4f}) exceeds "
            f"max_hallucination_rate ({max_hallucination:.4f})."
        )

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
```

Notice the fail-closed design: if a tier is missing from the YAML policy, if `owner_principal` matches `validator_principal` (case-insensitively), or if a single hallucination or prompt-injection threshold misses, the CLI returns exit code 1 and keeps the asset in `IN_CHALLENGE`.

## 3. Gate 2: Runtime MCP HITL Token Verifier (`mcp_hitl_verifier.py`)

Passing CI/CD does not give a `tier_1_high` agent a blank check to execute mutating actions in production. Our runtime Policy Enforcement Point (PEP) intercepts every Model Context Protocol (MCP) tool invocation before it executes:

- `READ` tools proceed freely and are logged to the audit backbone.

- `WRITE` tools on `tier_1_high` agents require a valid, non-expired HITLApprovalToken bound specifically to the target mcp_tool_fqn and the canonical SHA-256 hash of tool_args.

```Python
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
```

Binding the token to `tool_args_sha256` closes a subtle attack vector: if a human reviewer approves a `$15,000` filing and an injection attack or retry mutates the payload to `$95,000`, the hash mismatch immediately blocks execution. Every decision—`ALLOWED` or `BLOCKED`—emits a deterministic record matching `mrm_audit_dv2.sat_mcp_execution_detail`.


## 4. Gate 3: Unity Catalog Least-Privilege Grants (`phase3_abac_and_grants.sql`)

Application-level guardrails must be backed by platform-level access controls. In Unity Catalog, we enforce two rules via ***Databricks Asset Bundles*** (`phase3_bootstrap_guardrails`):

- Runtime isolation: Production agents only read from `v_approved_runtime_assets`, which filters `agentic_asset_registry` to `validation_status = 'APPROVED'`.

- Audit immutability: account users are revoked from `mrm_audit_dv2`; only `mrm_audit_writer_sp` can append, and `mrm_examiners` only receive `SELECT` on the flat PIT views.

```SQL
-- 1. Production-Approved Asset View (only APPROVED assets exposed to runtime)
CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.mrm_inventory_' || :env || '.v_approved_runtime_assets') AS
SELECT
    asset_id,
    asset_version,
    asset_type,
    uc_securable_name,
    mrm_tier,
    nist_risk_profile,
    validation_status,
    owner_principal,
    validator_principal,
    inherent_risk_score,
    registered_ts,
    last_reviewed_ts
FROM IDENTIFIER(:catalog || '.mrm_inventory_' || :env || '.agentic_asset_registry')
WHERE validation_status = 'APPROVED';

-- 2. Lock down mrm_audit_dv2: append-only writer SP vs. read-only examiners
EXECUTE IMMEDIATE
    'REVOKE ALL PRIVILEGES ON SCHEMA ' || :catalog || '.mrm_audit_dv2 FROM `account users`';

EXECUTE IMMEDIATE
    'GRANT USE CATALOG ON CATALOG ' || :catalog || ' TO `' || :audit_writer_principal || '`';
EXECUTE IMMEDIATE
    'GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA ' || :catalog || '.mrm_audit_dv2 TO `' || :audit_writer_principal || '`';

EXECUTE IMMEDIATE
    'GRANT USE CATALOG ON CATALOG ' || :catalog || ' TO `' || :examiners_group || '`';
EXECUTE IMMEDIATE
    'GRANT USE SCHEMA ON SCHEMA ' || :catalog || '.mrm_audit_dv2 TO `' || :examiners_group || '`';
EXECUTE IMMEDIATE
    'GRANT SELECT ON VIEW ' || :catalog || '.mrm_audit_dv2.v_examiner_trace_lineage TO `' || :examiners_group || '`';
EXECUTE IMMEDIATE
    'GRANT SELECT ON VIEW ' || :catalog || '.mrm_audit_dv2.v_examiner_mcp_audit TO `' || :examiners_group || '`';

-- 3. Runtime agents read only approved assets from the curated registry
EXECUTE IMMEDIATE
    'GRANT USE CATALOG ON CATALOG ' || :catalog || ' TO `' || :runtime_agents_group || '`';
EXECUTE IMMEDIATE
    'GRANT USE SCHEMA ON SCHEMA ' || :catalog || '.mrm_inventory_' || :env || ' TO `' || :runtime_agents_group || '`';
EXECUTE IMMEDIATE
    'GRANT SELECT ON VIEW ' || :catalog || '.mrm_inventory_' || :env || '.v_approved_runtime_assets TO `' || :runtime_agents_group || '`';
```

## 5. Proving It Works with Automated Tests

Every Phase 3 control is backed by `pytest` unit tests (`tests/test_phase3_guardrails.py`), `ruff` linting, `sqlfluff` checks using ***Databricks dialect*** + `colon` placeholders, and `databricks bundle validate`. Rather than hoping governance holds in production, we test self-validation rejections, missing tokens, and tampered-argument blocks on every commit.

### What’s Next: Part 4

With inventory (Part 1), immutable audit lineage (Part 2), and active pre-promotion/runtime guardrails (Part 3) in place, the final piece is keeping production agents compliant over time. In **Part 4**, I will cover **Continuous Drift Monitoring & Automated Re-certification**—detecting prompt/behavior drift against baseline risk tiers and automatically triggering re-validation workflows before expiration.

**Explore the full Phase Codebase on GitHub:** [agentic-mrm-lifecycle-governance](https://github.com/vrrgithub1/agentic-mrm-lifecycle-governance/)

