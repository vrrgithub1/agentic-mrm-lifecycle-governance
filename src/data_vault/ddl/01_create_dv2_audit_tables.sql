-- =============================================================================
-- Phase 2: Data Vault 2.0 Immutable Audit Backbone (Databricks Delta Lake)
-- Regulatory Alignment: FRB SR 26-2 Section VI (Documentation & Auditability)
--                       NIST AI RMF 1.0 (GOVERN 1.4, MEASURE 2.5)
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS mrm_audit_dv2
COMMENT 'Append-only Data Vault 2.0 audit warehouse for agentic AI lineage';

-- -----------------------------------------------------------------------------
-- 1. HUBS (Business Keys & First-Seen Registration)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.hub_agent_system (
    hk_agent_system_h STRING NOT NULL COMMENT 'SHA-256(UPPER(TRIM(agent_system_id)))',
    agent_system_id STRING NOT NULL COMMENT 'Business key matching UC agentic_asset_registry',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC timestamp when key was first observed',
    record_source STRING NOT NULL COMMENT 'Originating system (e.g., UC_CDF_INVENTORY)'
)
USING DELTA
COMMENT 'Hub of governed enterprise AI agent systems'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.enableChangeDataFeed' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.hub_agent_system
    ADD CONSTRAINT pk_hub_agent_system PRIMARY KEY (hk_agent_system_h) NOT ENFORCED;

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.hub_prompt_version (
    hk_prompt_version_h STRING NOT NULL COMMENT 'SHA-256(UPPER(TRIM(prompt_uc_uri_version)))',
    prompt_uc_uri_version STRING NOT NULL COMMENT 'Unity Catalog prompt URI + immutable version',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC timestamp when prompt version was first observed',
    record_source STRING NOT NULL COMMENT 'Originating system (e.g., UC_PROMPT_REGISTRY)'
)
USING DELTA
COMMENT 'Hub of versioned system prompt templates registered in Unity Catalog'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.hub_prompt_version
    ADD CONSTRAINT pk_hub_prompt_version PRIMARY KEY (hk_prompt_version_h) NOT ENFORCED;

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.hub_mcp_tool (
    hk_mcp_tool_h STRING NOT NULL COMMENT 'SHA-256(UPPER(TRIM(mcp_tool_fqn)))',
    mcp_tool_fqn STRING NOT NULL COMMENT 'Fully qualified UC MCP tool name (catalog.schema.tool)',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC timestamp when MCP tool was first observed',
    record_source STRING NOT NULL COMMENT 'Originating system (e.g., UC_MCP_REGISTRY)'
)
USING DELTA
COMMENT 'Hub of Model Context Protocol (MCP) tools callable by enterprise agents'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.hub_mcp_tool
    ADD CONSTRAINT pk_hub_mcp_tool PRIMARY KEY (hk_mcp_tool_h) NOT ENFORCED;

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.hub_agent_trace (
    hk_agent_trace_h STRING NOT NULL COMMENT 'SHA-256(UPPER(TRIM(otel_trace_id)))',
    otel_trace_id STRING NOT NULL COMMENT 'OpenTelemetry 128-bit trace identifier',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC timestamp when trace was ingested',
    record_source STRING NOT NULL COMMENT 'Originating telemetry collector (e.g., MLFLOW_OTEL)'
)
USING DELTA
COMMENT 'Hub of individual runtime agent execution traces'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);
ALTER TABLE workspace.mrm_audit_dv2.hub_agent_trace
    ADD CONSTRAINT pk_hub_agent_trace PRIMARY KEY (hk_agent_trace_h) NOT ENFORCED;

-- -----------------------------------------------------------------------------
-- 2. LINKS (Many-to-Many Execution & Tool Invocation Relationships)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.lnk_agent_execution (
    hk_agent_execution_l STRING NOT NULL
    COMMENT 'SHA-256(otel_trace_id^^agent_system_id^^prompt_uc_uri_version)',
    hk_agent_trace_h STRING NOT NULL COMMENT 'FK to hub_agent_trace',
    hk_agent_system_h STRING NOT NULL COMMENT 'FK to hub_agent_system',
    hk_prompt_version_h STRING NOT NULL COMMENT 'FK to hub_prompt_version',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC ingestion timestamp',
    record_source STRING NOT NULL COMMENT 'Originating telemetry collector'
)
USING DELTA
COMMENT 'Link binding an OpenTelemetry execution trace to exact agent and prompt versions'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.lnk_agent_execution
    ADD CONSTRAINT pk_lnk_agent_execution PRIMARY KEY (hk_agent_execution_l) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.lnk_agent_execution
    ADD CONSTRAINT fk_lnk_agent_execution_agent_trace
        FOREIGN KEY (hk_agent_trace_h)
        REFERENCES workspace.mrm_audit_dv2.hub_agent_trace (hk_agent_trace_h) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.lnk_agent_execution
    ADD CONSTRAINT fk_lnk_agent_execution_agent_system
        FOREIGN KEY (hk_agent_system_h)
        REFERENCES workspace.mrm_audit_dv2.hub_agent_system (hk_agent_system_h) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.lnk_agent_execution
    ADD CONSTRAINT fk_lnk_agent_execution_prompt_version
        FOREIGN KEY (hk_prompt_version_h)
        REFERENCES workspace.mrm_audit_dv2.hub_prompt_version (hk_prompt_version_h) NOT ENFORCED;


CREATE TABLE IF NOT EXISTS mrm_audit_dv2.lnk_trace_mcp_invocation (
    hk_trace_mcp_invocation_l STRING NOT NULL
    COMMENT 'SHA-256(otel_trace_id^^mcp_tool_fqn^^otel_span_id)',
    hk_agent_trace_h STRING NOT NULL COMMENT 'FK to hub_agent_trace',
    hk_mcp_tool_h STRING NOT NULL COMMENT 'FK to hub_mcp_tool',
    otel_span_id STRING NOT NULL COMMENT 'OpenTelemetry span ID disambiguating repeated tool calls',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC ingestion timestamp',
    record_source STRING NOT NULL COMMENT 'Originating telemetry collector'
)
USING DELTA
COMMENT 'Link recording each MCP tool invocation within an agent trace'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.lnk_trace_mcp_invocation
    ADD CONSTRAINT pk_lnk_trace_mcp_invocation PRIMARY KEY (hk_trace_mcp_invocation_l) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.lnk_trace_mcp_invocation
    ADD CONSTRAINT fk_lnk_trace_mcp_invocation_agent_trace
        FOREIGN KEY (hk_agent_trace_h)
        REFERENCES workspace.mrm_audit_dv2.hub_agent_trace (hk_agent_trace_h) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.lnk_trace_mcp_invocation
    ADD CONSTRAINT fk_lnk_trace_mcp_invocation_mcp_tool
        FOREIGN KEY (hk_mcp_tool_h)
        REFERENCES workspace.mrm_audit_dv2.hub_mcp_tool (hk_mcp_tool_h) NOT ENFORCED;


-- -----------------------------------------------------------------------------
-- 3. SATELLITES (Descriptive Context & Hash-Diff Change History)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.sat_agent_risk_profile (
    hk_agent_system_h STRING NOT NULL COMMENT 'FK to hub_agent_system',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC effective load timestamp',
    hd_agent_risk_profile STRING NOT NULL
    COMMENT 'SHA-256 hash diff of risk & governance attributes',
    mrm_tier STRING NOT NULL COMMENT 'tier_1_high | tier_2_medium | tier_3_low',
    inherent_risk_score DOUBLE NOT NULL COMMENT 'Deterministic 0-100 materiality score',
    validation_status STRING NOT NULL COMMENT 'DRAFT | IN_CHALLENGE | APPROVED | REVOKED',
    owner_principal STRING NOT NULL COMMENT 'Accountable model owner service principal or group',
    record_source STRING NOT NULL COMMENT 'Originating system (e.g., UC_CDF_INVENTORY)'
)
USING DELTA
COMMENT 'Insert-only history of agent risk tiering and validation status transitions'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.sat_agent_risk_profile
    ADD CONSTRAINT pk_sat_agent_risk_profile PRIMARY KEY (hk_agent_system_h, load_ts) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.sat_agent_risk_profile
    ADD CONSTRAINT fk_sat_agent_risk_profile_agent_system
        FOREIGN KEY (hk_agent_system_h)
        REFERENCES workspace.mrm_audit_dv2.hub_agent_system (hk_agent_system_h) NOT ENFORCED;


CREATE TABLE IF NOT EXISTS mrm_audit_dv2.sat_trace_telemetry (
    hk_agent_trace_h STRING NOT NULL COMMENT 'FK to hub_agent_trace',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC ingestion timestamp',
    hd_trace_telemetry STRING NOT NULL
    COMMENT 'SHA-256 hash diff of runtime telemetry attributes',
    foundation_model_endpoint STRING NOT NULL
    COMMENT 'UC or AI Gateway serving endpoint invoked',
    prompt_payload_sha256 STRING NOT NULL
    COMMENT 'SHA-256 digest of rendered input prompt (PII-safe)',
    response_payload_sha256 STRING NOT NULL
    COMMENT 'SHA-256 digest of final agent response (PII-safe)',
    input_tokens INT NOT NULL COMMENT 'Total prompt tokens consumed',
    output_tokens INT NOT NULL COMMENT 'Total completion tokens generated',
    latency_ms BIGINT NOT NULL COMMENT 'End-to-end trace execution duration in milliseconds',
    trace_status STRING NOT NULL COMMENT 'OK | ERROR | GUARDRAIL_BLOCKED',
    record_source STRING NOT NULL COMMENT 'Originating telemetry collector'
)
USING DELTA
COMMENT 'Satellite capturing cryptographic payload digests and runtime metrics per trace'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.sat_trace_telemetry
    ADD CONSTRAINT pk_sat_trace_telemetry PRIMARY KEY (hk_agent_trace_h, load_ts) NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.sat_trace_telemetry
    ADD CONSTRAINT fk_sat_trace_telemetry_agent_trace
        FOREIGN KEY (hk_agent_trace_h)
        REFERENCES workspace.mrm_audit_dv2.hub_agent_trace (hk_agent_trace_h) NOT ENFORCED;

CREATE TABLE IF NOT EXISTS mrm_audit_dv2.sat_mcp_execution_detail (
    hk_trace_mcp_invocation_l STRING NOT NULL COMMENT 'FK to lnk_trace_mcp_invocation',
    load_ts TIMESTAMP NOT NULL COMMENT 'UTC ingestion timestamp',
    hd_mcp_execution_detail STRING NOT NULL COMMENT 'SHA-256 hash diff of tool invocation details',
    tool_mutation_mode STRING NOT NULL COMMENT 'READ_ONLY | STATE_MUTATING',
    hitl_approval_token_sha256 STRING COMMENT 'SHA-256 digest of HITL approval token if required',
    tool_args_sha256 STRING NOT NULL COMMENT 'SHA-256 digest of tool input arguments',
    tool_output_sha256 STRING NOT NULL COMMENT 'SHA-256 digest of tool return payload',
    invocation_status STRING NOT NULL COMMENT 'SUCCESS | DENIED_BY_POLICY | TIMEOUT | ERROR',
    record_source STRING NOT NULL COMMENT 'Originating telemetry collector'
)
USING DELTA
COMMENT 'Satellite recording MCP tool mutation mode, HITL proof, and payload digests'
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.feature.allowColumnDefaults' = 'supported'
);

ALTER TABLE workspace.mrm_audit_dv2.sat_mcp_execution_detail
    ADD CONSTRAINT pk_sat_mcp_execution_detail PRIMARY KEY (hk_trace_mcp_invocation_l, load_ts)
    NOT ENFORCED;

ALTER TABLE workspace.mrm_audit_dv2.sat_mcp_execution_detail
    ADD CONSTRAINT fk_sat_mcp_execution_detail_trace_mcp_invocation
        FOREIGN KEY (hk_trace_mcp_invocation_l)
        REFERENCES workspace.mrm_audit_dv2.lnk_trace_mcp_invocation (hk_trace_mcp_invocation_l)
        NOT ENFORCED;
