# Agentic MRM & AI Lifecycle Governance (`agentic-mrm-lifecycle-governance`)

An end-to-end, regulatory-grade Model Risk Management (MRM) and AI Governance framework built on **Databricks Unity Catalog**, **Delta Lake**, **Data Vault 2.0**, and **Databricks Asset Bundles (DABs)**—aligned with Federal Reserve SR 11-7 / SR 26-2 principles and the NIST AI Risk Management Framework (AI RMF).

## Architecture Overview

This project implements a hybrid **Medallion + Data Vault 2.0** governance control plane:

1. **Curated Master Inventory (Gold Layer):** `mrm_inventory_<env>.agentic_asset_registry` serves as the authoritative registry for AI agents, foundation models, prompts, vector indexes, and MCP servers—enforcing domain rules (`CHECK` constraints, `NOT NULL`), Unity Catalog tags (`mrm_tier`), and idempotent `MERGE INTO` deduplication.
2. **Immutable Audit Backbone (Data Vault 2.0):** `mrm_audit_dv2` captures append-only (`delta.appendOnly = 'true'`) forensic lineage across Hubs, Links, and Satellites with SHA-256 payload hashing and Point-in-Time examiner views (`v_examiner_trace_lineage`, `v_examiner_mcp_audit`).
3. **Effective Challenge & Runtime Guardrails (Phase 3):** Automated red-teaming/validation gates, human-in-the-loop (HITL) token verification for mutating MCP tool calls, and circuit-breaker promotion blocks.

## Repository Structure

```text
├── databricks.yml                 # Databricks Asset Bundle configuration (environment-agnostic)
├── governance_policies/
│   └── unity_catalog/             # Phase 1: Catalog taxonomy, registry DDL, CHECK constraints & tags
├── src/
│   └── data_vault/
│       └── ddl/                   # Phase 2: Data Vault 2.0 Hubs, Links, Satellites & PIT examiner views
├── tests/                         # Unit and schema validation suites
└── docs/                          # Architecture diagrams and phase compliance specifications
```

### Quickstart: Local Setup & Deployment

#### 1. Authenticate to Databricks (stored locally in `~/.databrickscfg`)

```Bash
databricks auth login --host https://<your-workspace>.cloud.databricks.com
```

#### 2. Retrieve your Serverless SQL Warehouse ID

```Bash
databricks warehouses list
```

#### 3. Validate and Deploy the Asset Bundle

```Bash
databricks bundle validate --var="warehouse_id=<your-16-char-warehouse-id>"
databricks bundle deploy --var="warehouse_id=<your-16-char-warehouse-id>"
```

#### 4. VExecute Governance Bootstrap Jobs

```Bash
databricks bundle run phase1_bootstrap_governance
databricks bundle run phase2_bootstrap_governance
```

## Implementation Roadmap

- **[x] Phase 1:** Unity Catalog Taxonomy, Governed Tags & Curated Asset Registry (agentic_asset_registry)

- **[x] Phase 2:** Immutable Data Vault 2.0 Audit Backbone & Examiner Point-in-Time Views (mrm_audit_dv2)

- **[ ] Phase 3:** Effective Challenge Gates, MCP HITL Guardrails & Runtime Policy Enforcement

- **[ ] Phase 4:** Continuous Drift Monitoring, Automated Re-certification & Examiner Reporting
