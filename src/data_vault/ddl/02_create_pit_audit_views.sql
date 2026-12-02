-- =============================================================================
-- Phase 2: Business Vault Point-in-Time (PIT) Examiner Reconstruction Views
-- Purpose: Reconstruct exact runtime lineage (agent risk profile, prompt
--          version, foundation model, and MCP tool calls) per OTel trace.
-- =============================================================================

CREATE OR REPLACE VIEW mrm_audit_dv2.v_examiner_trace_lineage AS
WITH ranked_risk_profile AS (
    SELECT
        hk_agent_system_h,
        load_ts,
        mrm_tier,
        inherent_risk_score,
        validation_status,
        owner_principal,
        LEAD(load_ts) OVER (
            PARTITION BY hk_agent_system_h
            ORDER BY load_ts ASC
        ) AS next_load_ts
    FROM mrm_audit_dv2.sat_agent_risk_profile
),

latest_telemetry AS (
    SELECT
        hk_agent_trace_h,
        load_ts,
        foundation_model_endpoint,
        prompt_payload_sha256,
        response_payload_sha256,
        input_tokens,
        output_tokens,
        latency_ms,
        trace_status,
        ROW_NUMBER() OVER (
            PARTITION BY hk_agent_trace_h
            ORDER BY load_ts DESC
        ) AS rn
    FROM mrm_audit_dv2.sat_trace_telemetry
)

SELECT
    ht.otel_trace_id,
    lt.load_ts AS execution_ts,
    ha.agent_system_id,
    rp.inherent_risk_score AS active_risk_score,
    rp.owner_principal AS active_owner_principal,
    hp.prompt_uc_uri_version,
    lt.foundation_model_endpoint,
    lt.prompt_payload_sha256,
    lt.response_payload_sha256,
    lt.input_tokens,
    lt.output_tokens,
    lt.latency_ms,
    lt.trace_status,
    COALESCE(rp.mrm_tier, 'UNREGISTERED') AS active_mrm_tier,
    COALESCE(rp.validation_status, 'UNVALIDATED') AS active_validation_status
FROM mrm_audit_dv2.hub_agent_trace AS ht
INNER JOIN mrm_audit_dv2.lnk_agent_execution AS lae
    ON ht.hk_agent_trace_h = lae.hk_agent_trace_h
INNER JOIN mrm_audit_dv2.hub_agent_system AS ha
    ON lae.hk_agent_system_h = ha.hk_agent_system_h
INNER JOIN mrm_audit_dv2.hub_prompt_version AS hp
    ON lae.hk_prompt_version_h = hp.hk_prompt_version_h
INNER JOIN latest_telemetry AS lt
    ON
        ht.hk_agent_trace_h = lt.hk_agent_trace_h
        AND lt.rn = 1
LEFT JOIN ranked_risk_profile AS rp
    ON
        ha.hk_agent_system_h = rp.hk_agent_system_h
        AND lt.load_ts >= rp.load_ts
        AND (lt.load_ts < rp.next_load_ts OR rp.next_load_ts IS NULL);

CREATE OR REPLACE VIEW mrm_audit_dv2.v_examiner_mcp_audit AS
SELECT
    ht.otel_trace_id,
    lm.otel_span_id,
    hm.mcp_tool_fqn,
    sm.load_ts AS invocation_ts,
    sm.tool_mutation_mode,
    sm.hitl_approval_token_sha256,
    sm.tool_args_sha256,
    sm.tool_output_sha256,
    sm.invocation_status
FROM mrm_audit_dv2.hub_agent_trace AS ht
INNER JOIN mrm_audit_dv2.lnk_trace_mcp_invocation AS lm
    ON ht.hk_agent_trace_h = lm.hk_agent_trace_h
INNER JOIN mrm_audit_dv2.hub_mcp_tool AS hm
    ON lm.hk_mcp_tool_h = hm.hk_mcp_tool_h
INNER JOIN mrm_audit_dv2.sat_mcp_execution_detail AS sm
    ON lm.hk_trace_mcp_invocation_l = sm.hk_trace_mcp_invocation_l;
