-- =============================================================================
-- Phase 3 - Gate 3: Unity Catalog Least-Privilege Grants & Tag-Based Views
-- =============================================================================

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