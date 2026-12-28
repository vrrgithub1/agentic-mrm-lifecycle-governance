# Building an Immutable Audit Backbone for Agentic AI

## Part 2 of 4: Hybrid Medallion + Data Vault 2.0 on Databricks Unity Catalog

**By Venkat Rajadurai · AI Governance, Data Engineering**

If an examiner asks you what an AI agent was allowed to do at 2:14:07.331 PM last Tuesday, can you answer with certainty? Not what it is allowed to do today, but what prompt version, risk tier and MCP tool authorization were active at that exact millisecond.

For most teams running agentic systems, the honest answer is no. Logs are mutable, registry rows are overwritten and yesterday's truth is gone.

In Part 1, I introduced the Agentic MRM Lifecycle Governance project and the case for treating agents as governed, inventoried assets. This article goes one layer deeper and describes how to build an immutable audit backbone: an architecture that pairs an operational registry with append-only Data Vault 2.0 history on Databricks Unity Catalog.

*Who this series is for: model risk leads, data platform architects, AI governance teams and internal audit teams that need to reconstruct the control environment behind an agent decision.*

---

### 1. The Auditability Gap in Agentic AI

Traditional model governance assumes a relatively static object: a model version, a validation report and an approval date. Agentic AI breaks that assumption in three ways.

**Behavior is multi-turn.** A single user request can fan out into a trace containing many reasoning steps, each with different tool calls.

**Authority is dynamic.** The tools an agent can reach through the Model Context Protocol (MCP), along with read-only or mutating permissions, change as risk tiers are reassessed and prompts are revised.

**Configuration drifts.** A prompt edit or tier change is effectively a change to the control environment, yet in many systems it is implemented as a simple `UPDATE` statement.

Standard application logs and upsert-style registries fail regulatory examination for a simple reason: they are mutable. Rows can be updated, files can be rotated and the history that appears in a report may not be the history that actually occurred. Reconstructing a past state requires temporal, append-only history, not a current-state table with a `last_modified` column.

### 2. The Hybrid Medallion + Data Vault 2.0 Architecture

The design separates the problem into two zones with different jobs. One answers, "What is true now?" The other answers, "What was true then, and can you prove it?"

![Agentic MRM Governance Architecture](Agentic-MRM-Gov-DM.png)

**Figure 1: Agentic MRM Lifecycle Governance Data Model**

#### Zone 1: Curated Master Registry (`mrm_inventory_<env>`)

This is the operational Gold layer: the registry that governance teams and runtime services read during daily operations. It holds the current version of an agent, prompt, risk tier and MCP tool.

Two design choices matter here.

**Constraints that tell the truth.** Unity Catalog primary keys are informational and not enforced, so they do not prevent duplicates by themselves. The registry is paired with `NOT NULL` and `CHECK` constraints that reject invalid values at write time. For example, a risk tier is limited to an approved set of values instead of discovered to be invalid during an exam.

**Idempotent writes.** Loads use `MERGE INTO` keyed on the business key. A retried or replayed job converges to the same state instead of creating duplicates.

This zone is intentionally mutable. That is exactly why it cannot be the system of record for audit.

#### Zone 2: Immutable Audit Backbone (`mrm_audit_dv2`)

The audit zone models every observed change as an insert into a Data Vault 2.0 structure. Data is append-only: it is not updated or deleted.

The reference implementation contains:

- **4 Hubs:** `hub_agent_system`, `hub_prompt_version`, `hub_mcp_tool`, and `hub_agent_trace`
- **2 Links:** `lnk_agent_execution` and `lnk_trace_mcp_invocation`
- **3 Satellites:** `sat_agent_risk_profile`, `sat_trace_telemetry`, and `sat_mcp_execution_detail`

**Hubs** hold unique business keys and first-seen registration data. Each Hub row contains a deterministic hash key, the original business key, a load timestamp and a record source.

**Links** record relationships between Hubs. For example, `lnk_trace_mcp_invocation` connects an agent trace to an MCP tool invocation.

**Satellites** hold descriptive attributes and their history. A new row is appended when the descriptive attribute set changes, creating a timeline for risk status, telemetry and MCP execution details.

Because hash keys are deterministic, different pipelines can load the same business keys in parallel without lookups or sequence generators.

### 3. Code Spotlight

#### 3.1 Append-Only Hubs with SHA-256 Hash Keys

The key Databricks table property is `delta.appendOnly = true`. It makes the table reject `UPDATE` and `DELETE` operations, so immutability is enforced by the platform rather than by convention.

The implementation normalizes business keys before hashing. For example, hub keys are case-insensitive, trimmed and hashed with SHA-256:

```python
def generate_hash_key(*key_parts):
    normalized = "^^".join(
        str(part).strip().upper() if part not in (None, "") else "-1"
        for part in key_parts
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest().upper()
```

The corresponding Delta table definition creates a first-seen registration record:

```sql
CREATE TABLE IF NOT EXISTS mrm_audit_dv2.hub_agent_system (
    hk_agent_system_h STRING NOT NULL
        COMMENT 'SHA-256(UPPER(TRIM(agent_system_id)))',
    agent_system_id STRING NOT NULL,
    load_ts TIMESTAMP NOT NULL,
    record_source STRING NOT NULL
)
USING DELTA
TBLPROPERTIES (
    'delta.appendOnly' = 'true',
    'delta.enableChangeDataFeed' = 'true'
);
```

The append-only property does not stop a highly privileged user from dropping or altering the table. Unity Catalog grants should therefore give write access only to the load service principal and grant read-only access to examiners and other approved roles.

#### 3.2 Cryptographic Payload and Attribute Hashes

Prompts and tool payloads should not necessarily be stored as raw text in the audit warehouse. The reference implementation stores SHA-256 digests for:

- Rendered prompt payloads
- Final model responses
- MCP tool arguments
- MCP tool outputs
- HITL approval tokens

This preserves a tamper-evident connection to the original payload without duplicating PII or sensitive content in the audit tables:

```python
def digest_payload(raw_payload: str | None) -> str:
    normalized = "" if raw_payload is None else raw_payload
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest().upper()
```

Satellite records use a hash diff to detect descriptive attribute changes. If the foundation model, prompt digest, response digest, token count, latency or trace status changes, a new Satellite row is created. The Data Vault loader therefore keeps both the original evidence and a deterministic change marker.

#### 3.3 OTel Trace to Data Vault Transformation

An OpenTelemetry execution trace is transformed into a Data Vault load batch containing Hub, Link and Satellite records:

```python
batch = transform_trace_to_dv2(trace)

batch.hub_agent_trace
batch.hub_agent_system
batch.hub_prompt_version
batch.hub_mcp_tool

batch.lnk_agent_execution
batch.lnk_trace_mcp_invocation

batch.sat_trace_telemetry
batch.sat_mcp_execution_detail
```

The trace Hub carries the `otel_trace_id`. The agent system and prompt version are separate Hubs, and the agent execution Link binds them to the trace. Each MCP tool call creates a tool Hub row where first seen, an invocation Link keyed by trace, tool and span ID, and a Satellite containing mutation mode, payload digests and invocation status.

### 4. Point-in-Time Examiner Reconstruction

The `v_examiner_trace_lineage` view joins the trace, agent, prompt and telemetry Hubs and Links with the active risk profile at execution time. It uses a window function to determine which satellite version was effective between the trace load timestamp and the next profile change.

The `v_examiner_mcp_audit` view exposes the MCP tool invocation log:

```sql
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
```

An examiner can inspect mutating MCP tool calls and verify whether an approval token was present during an incident window:

```sql
SELECT
    otel_trace_id,
    otel_span_id,
    mcp_tool_fqn,
    invocation_ts,
    tool_mutation_mode,
    hitl_approval_token_sha256,
    invocation_status
FROM mrm_audit_dv2.v_examiner_mcp_audit
WHERE tool_mutation_mode = 'STATE_MUTATING'
  AND invocation_ts BETWEEN
      TIMESTAMP '2026-12-01 14:00:00'
      AND TIMESTAMP '2026-12-01 15:00:00';
```

The result provides the tool, exact invocation timestamp, mutation mode, approval-token hash and execution status. The examiner does not have to understand the Data Vault joins.

### 5. Why This Holds Up Under Examination

Put the two zones together and the story becomes straightforward.

The registry gives operations a fast, validated, current view.

The audit backbone gives risk, compliance and internal audit an append-only timeline.

When someone asks why an agent invoked a mutating tool last month, the answer does not have to be reconstructed from logs and memory. It can be reconstructed from trace IDs, prompt and agent Hubs, risk-profile Satellites and MCP invocation evidence.

The important distinction is that append-only tables prevent accidental overwrite, but they do not replace access controls or operational safeguards. Unity Catalog grants, secure service principals, retention policies and privileged operations remain essential.

### 6. What Comes Next: Part 3

An audit trail tells you what happened. It does not stop the wrong thing from happening.

In Part 3, I will cover effective challenge and runtime guardrails: automated validation gates that block unsafe agent versions from promotion, human-in-the-loop token verification for mutating MCP tools and the audit decisions written back to the backbone described here.

Explore the full project on GitHub:

[agentic-mrm-lifecycle-governance](https://github.com/vrrgithub1/agentic-mrm-lifecycle-governance)
