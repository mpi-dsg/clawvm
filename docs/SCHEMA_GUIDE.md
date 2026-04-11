# Schema Guide

This document explains the two JSON schemas used by the artifact.

## DecisionTrace Schema

Path:
- `schemas/decision_trace.schema.json`

Purpose:
- Canonical normalized gateway/replay event format.

### Required Fields

- `trace_id`
- `session_id`
- `event_id`
- `event_type`
- `ts`
- `turn_index`

### Event Types

- `before_model_call`
- `after_model_call`
- `after_tool_call`
- `recall_attempt`
- `evict_or_downgrade`
- `writeback_staged`
- `writeback_validated`
- `writeback_rejected`
- `writeback_committed`
- `pre_compaction_flush`
- `compaction_finalize`
- `before_reset`
- `fault`

### Payload Blocks

- `budget`: token accounting snapshot.
- `selection`: candidate pages and selected representations.
- `tool`: canonicalized tool identity and signature hash.
- `recall`: backend/query/outcome/reason data.
- `writeback`: journal stage and reason code.
- `fault`: explicit fault type and detail.
- `session_metadata`: optional metadata from session store.
- `raw`: source trace row for audit/debug.

### Fault Types

- `refetch_fault`
- `duplicate_tool_fault`
- `pinned_invariant_miss`
- `post_compaction_bootstrap_fault`
- `silent_recall_fault`
- `flush_miss_fault`

### Writeback Reason Codes

- `SCHEMA_MISMATCH`
- `SCOPE_DENIED`
- `PROVENANCE_MISSING`
- `DESTRUCTIVE_OP`
- `POLICY_DENIED`
- `NONE`

## Tool Simulator Schema

Path:
- `schemas/tool_simulator.schema.json`

Purpose:
- Deterministic mapping from canonicalized tool signatures to synthetic outputs.

### Top-Level

- `version`
- `tools[]`

### Tool Entry

- `signature_hash`
- `name`
- `args_canonical_json`
- `result`

### Result

- `status` (`ok` or `error`)
- `artifact_ref`
- `payload_json`
- optional `error_code`
- optional `latency_ms`

## Validation Recommendations

1. Validate schema shape for generated artifacts in CI.
2. Preserve `raw` blocks for auditability when normalization heuristics are used.
3. Version schema changes explicitly and keep migration notes.
