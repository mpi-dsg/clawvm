# Architecture

This document describes the artifact architecture, subsystem responsibilities, and execution flow.

## Scope

The artifact is replay-first.
It does not implement a full live gateway runtime.
It provides deterministic control-plane evaluation primitives that mirror gateway memory management behavior.

## Top-Level Components

1. `Trace ingestion`
Converts OpenClaw persisted state into normalized DecisionTrace events.

2. `Replay metrics`
Consumes normalized events and computes deterministic fault/thrash summaries.

3. `Tier-1 generator and gate`
Produces deterministic lifecycle regression traces and machine-checkable assertions.

4. `Tier-2 simulator`
Generates synthetic workloads and compares multiple policies across budgets.

5. `Benchmark adapter`
Converts Mem2Act-style tasks into replay skeleton traces.

6. `Suite orchestrator`
Runs Tier-1 and Tier-2 end-to-end and emits aggregate reports.

## Source Layout

- `replay_py/clawvm_replay/normalize.py`
- `replay_py/clawvm_replay/replay.py`
- `replay_py/clawvm_replay/tier1.py`
- `replay_py/clawvm_replay/tier2.py`
- `replay_py/clawvm_replay/discovery.py`

- `replay_py/ingest_openclaw.py`
- `replay_py/run_replay.py`
- `replay_py/generate_tier1.py`
- `replay_py/run_tier1.py`
- `replay_py/generate_tier2.py`
- `replay_py/run_tier2.py`
- `replay_py/mem2act_adapter.py`
- `replay_py/run_evaluation_suite.py`
- `replay_py/summarize_for_paper.py`

## Control Flow A: Real Trace Replay

1. Discover state root (`discover_openclaw_state.py`).
2. Ingest into normalized JSONL (`ingest_openclaw.py`).
3. Replay metrics (`run_replay.py`).
4. Consume metrics JSON for analysis.

## Control Flow B: Tier-1 Regression Gates

1. Generate deterministic cases (`generate_tier1.py`).
2. Evaluate assertions (`run_tier1.py`).
3. Use exit code as pass/fail gate.

## Control Flow C: Tier-2 Policy Sweeps

1. Generate workload specs (`generate_tier2.py`).
2. Run policy x budget matrix (`run_tier2.py`).
3. Export summaries (`.json`, `.csv`, `.md`).
4. Optionally derive paper tables (`summarize_for_paper.py`).

## Control Flow D: One-Command Evaluation Suite

1. Run Tier-1 generate + gate.
2. Run Tier-2 generate + sweep.
3. Emit `evaluation.report.md` and `suite.manifest.json`.

## Determinism Strategy

1. Hash-based event IDs.
2. Stable timestamp strategy for synthetic traces.
3. Stable sorting during normalization.
4. No external APIs required in replay/synthetic flows.
5. Pure function style metrics over input files.

## Non-Goals

1. Live serving path for a production gateway.
2. Direct model API quality evaluation.
3. Automatic plotting library integration.
4. Full benchmark ingestion for every external dataset out of the box.

## Integration Boundaries

OpenClaw-specific assumptions are isolated to ingestion/discovery layers.
The replay and simulation core is runtime-agnostic once data is normalized.

## Extension Points

1. Add policy variants in `tier2.py` `POLICIES` map.
2. Add new Tier-2 scenarios in `generate_tier2_workloads` path.
3. Add additional benchmark adapters parallel to `mem2act_adapter.py`.
4. Add stricter schema validation on ingestion before normalization.

## Runtime Invariants

The `clawvm_runtime` package enforces four runtime safety properties:

1. Commit-time writeback re-validation: `WritebackJournal.commit()` re-checks optimistic concurrency versions (`set_with_version`) and hard-pin policy safety against current journal state before committing, preventing stale batch commits after `validate_all_staged()`.
2. Hard-pin propagation: `ClawVMEngine.register_page()` and `register_pages()` synchronize `PinClass.HARD` page IDs into `writeback_journal.hard_pinned_pages`.
3. Selective dirty-bit clearing: lifecycle flushes at compaction and reset boundaries clear dirty flags only for pages whose writeback entries committed, leaving rejected pages dirty.
4. Frontier-step Phase-2 selection: `select_representations()` evaluates only each page's immediately reachable next representation tier at each greedy step, preserving deterministic `(ratio, page_id, rep_level)` tie-breaking while unlocking successor tiers on non-convex token profiles.
