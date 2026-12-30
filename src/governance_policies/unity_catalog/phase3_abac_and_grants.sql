-- =============================================================================
-- Phase 3 - Gate 3: Unity Catalog Least-Privilege Grants & Tag-Based Views
-- =============================================================================
-- Adjust <catalog>, <environment_tier>, and principal names to match your workspace.

-- 1. Production-Approved Asset View (only APPROVED assets exposed to runtime)
CREATE OR REPLACE VIEW mrm_inventory_${environment_tier}.v_approved_runtime_assets AS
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
FROM mrm_inventory_${environment_tier}.agentic_asset_registry
WHERE validation_status = 'APPROVED';

-- 2. Lock down mrm_audit_dv2: append-only writer SP vs. read-only examiners
REVOKE ALL PRIVILEGES ON SCHEMA mrm_audit_dv2 FROM `account users`; -- noqa: RF05

GRANT USE CATALOG ON CATALOG ${catalog} TO `mrm_audit_writer_sp`;
GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA mrm_audit_dv2 TO `mrm_audit_writer_sp`;

GRANT USE CATALOG ON CATALOG ${catalog} TO `mrm_examiners`;
GRANT USE SCHEMA, SELECT ON VIEW mrm_audit_dv2.v_examiner_trace_lineage TO `mrm_examiners`;
GRANT USE SCHEMA, SELECT ON VIEW mrm_audit_dv2.v_examiner_mcp_audit TO `mrm_examiners`;

-- 3. Runtime agents read only approved assets from the curated registry
GRANT USE CATALOG ON CATALOG ${catalog} TO `mrm_runtime_agents`;
GRANT USE SCHEMA, SELECT ON VIEW mrm_inventory_${environment_tier}.v_approved_runtime_assets
TO `mrm_runtime_agents`;
