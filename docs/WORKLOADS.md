# Workloads

This document defines workload intent, composition, and expected stress signatures.

## Tier-1 Workloads (Regression Contracts)

Tier-1 is pass/fail oriented.
Each scenario targets one failure class.

### 1. `post_compaction_bootstrap`

Intent:
- Verify post-compaction bootstrap invariant visibility.

Expected signal:
- `post_compaction_bootstrap_fault >= 1` in synthetic failing trace.

### 2. `reset_dirty_flush_miss`

Intent:
- Ensure dirty state at reset boundary maps to flush miss faults.

Expected signal:
- `flush_miss_fault >= 1`.

### 3. `threshold_jump_race`

Intent:
- Simulate sudden token-pressure compaction boundary race.

Expected signal:
- `flush_miss_fault >= 1`.

### 4. `silent_recall_visibility`

Intent:
- Ensure deny/error recall empties are not treated as no-match.

Expected signal:
- `silent_recall_fault >= 1`.

### 5. `unsafe_persistence_rejection`

Intent:
- Ensure destructive writeback attempts are rejected and reason-coded.

Expected signal:
- `writeback_rejected_total >= 1`
- `writeback_rejected_by_reason.DESTRUCTIVE_OP >= 1`

### 6. `evidence_churn_duplicate_tool`

Intent:
- Trigger repeated equivalent tool execution after context loss.

Expected signal:
- `duplicate_tool_fault >= 1` (heuristic path in Tier-1 runner).

## Tier-2 Workloads (Policy Comparison)

Tier-2 is comparative and budget-sensitive.

### 1. `tier2_interruption_heavy`

Stress model:
- Topic A/B switching with compactions and a reset.

Primary signals:
- `flush_miss_fault`
- `silent_recall_fault`
- oracle-gap behavior under moderate budget pressure.

### 2. `tier2_evidence_heavy`

Stress model:
- Repeated demand for large evidence pages.

Primary signals:
- `refetch_fault`
- `duplicate_tool_fault`
- token/fidelity tradeoff.

### 3. `tier2_lifecycle_torture`

Stress model:
- Frequent compaction and reset with persistent dirty pages.

Primary signals:
- `flush_miss_fault`
- writeback commit/miss events.

### 4. `tier2_multisession_interference`

Stress model:
- Two sessions interleaved with competing evidence needs.

Primary signals:
- fairness-induced pressure and downstream fault inflation.

## Workload Authoring Rules

1. Keep deterministic timestamps and IDs.
2. Use explicit `lifecycle` fields in turns.
3. Include `dirty_pages` whenever writeback semantics are under test.
4. Include tool signatures on evidence pages when duplicate-tool behavior is intended.
5. Keep scenario descriptions explicit and stable.

## Extending Workloads

To add a new Tier-2 workload:

1. Add scenario builder in `replay_py/clawvm_replay/tier2.py`.
2. Register in `generate_tier2_workloads`.
3. Regenerate specs via `generate_tier2.py`.
4. Run `run_tier2.py` across all policies and baseline budgets.
5. Update this document with stress intent and expected signals.
