# Metrics

This document defines artifact metrics and interpretation conventions.

## 1. Fault Families

Fault counters are grouped into:

1. Prompt-residency faults.
2. Lifecycle/durability faults.

### Prompt-Residency Faults

- `refetch_fault`
- `duplicate_tool_fault`
- `pinned_invariant_miss`
- `post_compaction_bootstrap_fault`

### Lifecycle Faults

- `silent_recall_fault`
- `flush_miss_fault`

## 2. Replay Metrics (`run_replay.py`)

Primary outputs:

- `event_count`
- `session_count`
- `before_model_call_count`
- `faults_explicit`
- `faults_heuristic`
- `writeback_rejected_total`
- `writeback_rejected_by_reason`
- `total_faults`
- `hits_proxy`
- `thrash_index`

## 3. Tier-1 Metrics (`run_tier1.py`)

Per-case summary includes:

- `total_faults`
- `thrash_index`
- `writeback_rejected_total`

Tier-1 is gate-oriented, not optimization-oriented.

## 4. Tier-2 Metrics (`run_tier2.py`)

Per run:

- `turns`
- `demands`
- `hits`
- `hit_rate`
- `token_usage_total`
- `avg_tokens_per_turn`
- `tool_calls_total`
- `faults.*`
- `writeback.commit_events`
- `writeback.committed_dirty_pages`
- `writeback.miss_events`
- `total_faults`
- `thrash_index`
- `quality_proxy`
- oracle enrichments:
  - `oracle_faults`
  - `oracle_gap_faults`
  - `oracle_gap_thrash`

## 5. Derived Tables (`summarize_for_paper.py`)

Metrics summarized for target-vs-baseline reductions:

- `total_faults`
- `fault_duplicate_tool`
- `fault_flush_miss`
- `thrash_index`

## 6. Thrash Interpretation

Higher thrash implies:

1. Poor residency match to demand.
2. Over-eviction or under-allocation pressure.
3. Potential policy headroom if oracle gap is large.

Lower thrash implies:

1. More stable resident set.
2. Fewer avoidable miss/fault events.

## 7. Oracle Gap Interpretation

`oracle_gap_faults = online_total_faults - oracle_total_faults`

Interpretation:

1. Large positive gap suggests online policy improvement room.
2. Near-zero gap suggests budget/workload floor dominates.

## 8. Metric Hygiene Rules

1. Never compare runs across different workload sets without labeling.
2. Always report budget and policy set with each table.
3. Keep strict and optimistic retrieval-only baselines separated.
4. Do not mix Tier-1 gates and Tier-2 optimization metrics in one claim.
5. Keep seed/time assumptions deterministic for synthetic workflows.
