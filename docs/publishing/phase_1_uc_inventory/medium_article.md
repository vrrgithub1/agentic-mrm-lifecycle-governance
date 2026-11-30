# Governing Agentic AI in Banking: Mapping SR 26-2 & NIST AI RMF onto Databricks Unity Catalog

## Part 1 of 4: Translating regulatory prose into policy-as-code, deterministic risk tiering, and governed Unity Catalog securables

You cannot govern, validate or monitor a model you don't know exists. That principle sat at the heart of the Federal Reserve's **SR 11–7** for fifteen years, and it carries forward into **SR 26–2**, the revised interagency guidance issued in April 2026, which supersedes **SR 11–7**. **SR 26–2** retains the model inventory expectation. It also shifts toward a risk-based, materiality-driven approach, and it leaves banks more room to tailor their controls.

Here is the gap I want to address. **SR 26–2** states in a footnote that generative and agentic AI models are novel and rapidly evolving, and are not within the scope of the guidance. It tells banks to use their own risk management and governance practices for what it doesn't cover. This project is one practical way to do that. Banks are still deploying agents, and the risks don't stop at a scope line. A credit model's inputs can come from an agent, and an agent can call a tool that reads customer records or changes system state. Without guidance written for agents, many institutions will have to extend their own frameworks voluntarily, and defend that choice to examiners.

Conventional models were easy to inventory. An **XGBoost credit-scoring model** had one artifact, a fixed training set, deterministic outputs and an annual validation. An enterprise agent is none of those things. It is assembled at runtime from a foundation model endpoint, versioned system prompts, a retrieval index and external **Model Context Protocol (MCP)** tools. Consider a developer who embeds a system prompt in a notebook and connects an uncatalogued MCP tool to a production database. In that case, model risk governance fails before any evaluation code has been written.

To explore a practical answer, I am building [agentic-mrm-lifecycle-governance](https://github.com/vrrgithub1/agentic-mrm-lifecycle-governance/), an open-source reference architecture. It applies the principles in **SR 26–2** (and the **SR 11–7** practices it builds on) and the **NIST AI Risk Management Framework (AI RMF 1.0)** to Databricks Unity Catalog and a Data Vault 2.0 audit warehouse. It uses synthetic data, it is a reference design rather than legal or compliance advice, and the thresholds in it are illustrative defaults that each institution would set for itself.

*Who this series is for: model risk leads, data platform architects and AI governance teams who need to bring agents into an inventory.*

**In Phase 1 (Foundation and Unified Inventory)**, we build the control plane: regulatory expectations as machine-readable policy-as-code, automated inherent risk tiering, and every agentic component registered as a governed Unity Catalog securable.

![Figure 1: Agentic model risk management control plane](diagram_control_plane.png)

---

### 1. Translating Regulatory Prose into Policy-as-Code

Most AI governance initiatives stall because regulatory requirements live in 60-page PDF policy documents while engineering workflows live in Git and CI/CD pipelines. If an MRM validator and a platform engineer cannot point to the exact same configuration file, compliance becomes manual theater.

We bridge **SR 26–2 and NIST AI RMF (`GOVERN 1`, `MAP 1`, `MEASURE 2`, `MANAGE 2`)**
inside a version-controlled YAML crosswalk ( `governance_policies/crosswalk/sr26_2_nist_ai_rmf_mapping.yaml`). Every control maps an exact regulatory citation to a technical enforcement mechanism and a downstream Data Vault 2.0 audit table:

```yaml
# Illustrative defaults for this reference architecture, not regulatory limits.
# Each institution sets its own thresholds.

materiality_tiers:
  tier_1_high:
    description: "Autonomous customer-facing decisions, credit/underwriting, AML/BSA, or write-capable MCP tools."
    requires_independent_challenge: true
    requires_hitl_approval: true
    max_hallucination_rate: 0.01
    revalidation_cadence_days: 90

controls:
  - control_id: "MRM-INV-001"
    sr26_2_ref: "Section III (Model Inventory & Documentation)"
    nist_rmf_ref: "GOVERN 1.2 / MAP 1.1"
    control_objective: "Every foundation model, prompt version, vector index, and MCP tool must be cataloged with owner and materiality tier."
    technical_enforcement: "Unity Catalog Governed Tags (mrm_tier, nist_risk_profile, owner_principal)"
    dv2_audit_tables: ["HUB_AGENT_SYSTEM", "SAT_AGENT_RISK_PROFILE"]
```

By expressing thresholds (such as `max_hallucination_rate: 0.01`, `revalidation_cadence_days: 90`, and `requires_hitl_approval: true`) as illustrative defaults in structured YAML, downstream CI/CD gates and monitoring jobs consume the exact same ruleset that an institution's Risk Committee calibrates and approves.

### 2. Deterministic Inherent Risk Tiering (`materiality_scorer.py`)

Under `SR 26–2`'s materiality principle and NIST MAP 1, governance rigor must be proportional to materiality. Applying a 90-day independent validation cycle to an internal Markdown formatting helper wastes MRM capacity; letting an AML Suspicious Activity Report (SAR) drafting agent bypass independent challenge invites regulatory enforcement.

Rather than relying on subjective spreadsheets during intake, `src/validation/materiality_scorer.py` implements a deterministic Pydantic-validated scoring engine (0–100 scale) evaluating five structural risk dimensions:

- **Regulated Domain (+35):** Credit, underwriting, AML/BSA, capital, or financial reporting.

- **Autonomous Write Tools (+30):** MCP tools capable of mutating state, transactions, or system records.

- **External Customer Exposure (+15):** Direct interaction with banking customers.

- **Sensitive Data Scope (+15):** Access to regulated PII or PCI data.

- **Compensating Controls (-10):** Enforced Human-in-the-Loop (HITL) approval gates prior to tool execution.

```Python
if bounded_score >= 60.0 or (inputs.regulated_domain and inputs.autonomous_write_tools):
    tier = MRMTier.TIER_1_HIGH
elif bounded_score >= 30.0:
    tier = MRMTier.TIER_2_MEDIUM
else:
    tier = MRMTier.TIER_3_LOW
```

Notice the hard override rule: **any agent operating in a regulated banking domain with state-mutating MCP write tools is automatically elevated to `tier_1_high`**, regardless of compensating controls. That guarantees mandatory independent validation (`"effective challenge"`) and `human-in-the-loop` sign-off before production promotion.

### 3. Enforcing Unified Inventory in Databricks Unity Catalog

Once scored, every component of the agentic graph—the orchestrator agent, foundation model, prompt template, vector search index, and MCP servers—is registered inside a unified Unity Catalog schema (`mrm_inventory`) deployed via Databricks Asset Bundles (`databricks.yml`).

We enforce strict taxonomy constraints using Unity Catalog Governed Tags alongside an append-tracked Delta Lake registry with Change Data Feed (`delta.enableChangeDataFeed = true`) enabled:

```SQL
CREATE TAG IF NOT EXISTS mrm_tier ALLOWED_VALUES ('tier_1_high', 'tier_2_medium', 'tier_3_low');
CREATE TAG IF NOT EXISTS validation_status ALLOWED_VALUES (
    'DRAFT', 'IN_CHALLENGE', 'APPROVED', 'REVOKED'
);
CREATE TAG IF NOT EXISTS nist_rmf_function ALLOWED_VALUES ('GOVERN', 'MAP', 'MEASURE', 'MANAGE');
```

Why track both Unity Catalog tags and a Delta registry table?

**Governed Tags attach directly to UC securables (`models`, `functions`, `tables`, `volumes`)**, enabling `attribute-based access control (ABAC)` policies in Phase 3 to block unvalidated assets (`validation_status != 'APPROVED'`) at runtime.

The Delta Registry (`agentic_asset_registry`) captures Change Data Feed events that stream directly into our **Data Vault 2.0 audit warehouse** in Phase 2, preserving an immutable history of every ownership transfer, risk score recalculation, and status transition.

### 4. Treating Governance as Tested Software

Every SQL DDL script, YAML control crosswalk, and Python risk scorer in the repository is validated automatically on every commit via GitHub Actions (`ruff`, `sqlfluff --dialect databricks`, and `pytest`). If someone modifies a materiality threshold or alters a Unity Catalog tag taxonomy, automated unit tests verify structural and regulatory invariants before merge.

**What's Next: Phase 2 — Immutable Audit Trails in Data Vault 2.0**
A unified inventory tells examiners what agents exist today. In Phase 2, we build the **Data Vault 2.0 Audit Backbone** on **Delta Lake—modeling `SHA-256 Hubs`, `Links`, and `Satellites`** to ingest OpenTelemetry execution spans and Unity Gateway logs so an examiner can deterministically reconstruct the exact prompt, model weights, MCP tool calls, and validator sign-off behind any historical agent decision.

Explore the full Phase 1 codebase (`v0.1.0-phase1`) on GitHub: [agentic-mrm-lifecycle-governance](https://github.com/vrrgithub1/agentic-mrm-lifecycle-governance/)

