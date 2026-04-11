# Code Map

This is a file-by-file implementation map with purpose and key functions.

## Replay Core Package

### `replay_py/clawvm_replay/discovery.py`

Purpose:
- Scan candidate directories for OpenClaw-like state footprints.

Key functions:
- `discover_openclaw_candidates`
- `pick_best_candidate`

Inputs:
- Search roots.

Outputs:
- Candidate list with score, sample files, and counts.

### `replay_py/clawvm_replay/normalize.py`

Purpose:
- Normalize OpenClaw `sessions.json` and transcript `*.jsonl` into DecisionTrace rows.

Key functions:
- `normalize_openclaw_events`
- `write_jsonl`
- `write_json`

Important behavior:
- Schema-tolerant field picking.
- Hash-stable `event_id` generation.
- Session metadata attachment from `sessions.json`.

### `replay_py/clawvm_replay/replay.py`

Purpose:
- Compute deterministic replay summaries and fault counters.

Key functions:
- `read_jsonl`
- `compute_metrics`
- `write_json`

Important behavior:
- Counts explicit and heuristic faults.
- Tracks writeback rejections by reason.
- Computes thrash proxy.

### `replay_py/clawvm_replay/tier1.py`

Purpose:
- Build deterministic lifecycle regression scenarios and assertions.

Key functions:
- `generate_selected_scenarios`
- scenario builders:
  - `scenario_post_compaction_bootstrap`
  - `scenario_reset_dirty_flush_miss`
  - `scenario_threshold_jump_race`
  - `scenario_silent_recall_visibility`
  - `scenario_unsafe_persistence_rejection`
  - `scenario_evidence_churn_duplicate_tool`

### `replay_py/clawvm_replay/tier2.py`

Purpose:
- Define policies and workloads, run deterministic policy simulation, and summarize oracle gap.

Key structures:
- `POLICIES`
- `DEFAULT_BUDGETS`

Key functions:
- `generate_tier2_workloads`
- `simulate_workload`
- `summarize_with_oracle_gap`
- `render_markdown_summary`

## CLI Entry Points

### `replay_py/discover_openclaw_state.py`

Purpose:
- User-facing wrapper around discovery.

### `replay_py/ingest_openclaw.py`

Purpose:
- User-facing ingestion command.

### `replay_py/run_replay.py`

Purpose:
- Replay metrics command for normalized traces.

### `replay_py/mem2act_adapter.py`

Purpose:
- Convert Mem2Act task JSONL into synthetic replay skeletons.

### `replay_py/generate_tier1.py`

Purpose:
- Emit Tier-1 event/assertion/manifest files.

### `replay_py/run_tier1.py`

Purpose:
- Evaluate Tier-1 assertions and gate exit code.

### `replay_py/generate_tier2.py`

Purpose:
- Emit Tier-2 workload specifications.

### `replay_py/run_tier2.py`

Purpose:
- Run policy x budget matrix and emit summaries.

### `replay_py/run_preliminary_suite.py`

Purpose:
- One-command orchestrator for Tier-1 and Tier-2.

### `replay_py/summarize_for_paper.py`

Purpose:
- Convert Tier-2 CSV into paper-style percentage reduction tables.

## ClawVM Runtime Library

### `clawvm_runtime/types.py`

Purpose:
- Shared types, constants, and representation utilities for the runtime.

Key structures:
- `REPRESENTATIONS` — ordered fidelity levels: none → pointer → structured → compressed → full.
- `REP_INDEX` — name-to-index map for representation comparison.
- `PageType` — enum: bootstrap_policy, constraint, plan, preference, evidence, conversation_segment.
- `PinClass` — enum: hard, soft, none.
- `FaultType` — enum of six observable fault types.
- `WritebackStatus` — enum: staged, validated, rejected, committed.
- `RejectionReason` — enum of writeback rejection causes.
- `LifecycleBoundary` — enum: compaction, reset, eviction, explicit_save.
- `Page` — dataclass with token costs, utility, recompute cost, pin class, and serialization.

Key functions:
- `coerce_rep`, `rep_meets`, `max_rep`, `next_rep` — representation ordering helpers.
- `tool_signature` — SHA-256 hash for tool-call deduplication.

### `clawvm_runtime/page_table.py`

Purpose:
- Per-session metadata store for typed pages. Tracks dirty flags, recency, selected representations, and tool signatures.

Key structures:
- `PageEntry` — runtime state for a single page (current repr, recency, dirty flag).
- `SessionPageTable` — per-session page table with full lifecycle support.

Key functions:
- `add_page`, `remove_page`, `get_page` — page CRUD.
- `mark_dirty`, `mark_dirty_many`, `clear_all_dirty` — dirty-state management.
- `touch_recency` — exponential decay (0.88) with demand-based refresh.
- `update_selected` — apply selection results to page entries.
- `record_tool_signature` — track signatures, return duplicate flag.
- `handle_compaction`, `handle_reset` — lifecycle boundary transitions.
- `bootstrap_pages`, `hard_pinned_pages` — filtered page queries.

### `clawvm_runtime/selector.py`

Purpose:
- Two-phase deterministic prompt assembly under a token budget.

Key structures:
- `PolicyConfig` — knobs: auto_pin_hard, prefetch_pointer, writeback policies, upgrade_mode (none/recency/clawvm/oracle).
- `CLAWVM_POLICY` — default policy instance.
- `Demand` — page demand with required representation.
- `SelectionResult` — selected representations, tokens used, unmet demands.

Key functions:
- `select_representations` — phase 1: install hard-pinned + demanded pages at minimum cost; phase 2: greedy upgrades by marginal utility per token.
- `_upgrade_score` — per-mode scoring (recency, pin boost, recompute cost, oracle lookahead).

### `clawvm_runtime/writeback.py`

Purpose:
- Three-phase lifecycle-aware writeback protocol: staging → validation → commit.

Key structures:
- `WritebackEntry` — a single staged update with op, scope, evidence ref, and status.
- `WritebackJournal` — manages the full writeback lifecycle per session.

Key functions:
- `stage` — append a constrained update tuple.
- `validate`, `validate_all_staged` — schema, provenance, scope, and non-destructive checks.
- `commit`, `commit_all_validated` — apply validated updates.
- `flush_at_boundary` — stage+validate+commit dirty pages at compaction/reset.

Important behavior:
- Four validation rules: schema match, non-destructive op, provenance required, scope allowed.
- Rejection reasons tracked for metrics.

### `clawvm_runtime/fault_observer.py`

Purpose:
- Instruments paging and lifecycle behavior with observable faults.

Key structures:
- `FaultEvent` — a single fault with type, page_id, turn index, and detail.
- `FaultObserver` — per-session fault detector with hit/demand counters.

Key functions:
- `check_demand` — checks whether a page demand is satisfied; emits refetch, duplicate_tool, or pinned_invariant_miss faults.
- `check_post_compaction_bootstrap` — verifies bootstrap pages are re-established after compaction.
- `check_silent_recall` — detects denied/errored recall with zero results.
- `check_flush_miss` — detects dirty pages at a lifecycle boundary without writeback.

Important behavior:
- Computes `thrash_index` as total_faults / (hits + 1).

### `clawvm_runtime/trace.py`

Purpose:
- Append-only JSONL event logger for audit and deterministic replay.

Key structures:
- `DecisionTrace` — per-session logger with optional file output.

Key functions:
- `log_selection` — records per-turn selection decisions and budget usage.
- `log_fault`, `log_faults` — records fault events.
- `log_writeback` — records writeback committed/rejected entries.
- `log_lifecycle` — records compaction, reset, and session transitions.
- `log_tool_call` — records tool invocations with duplicate flags.
- `log_recall` — records recall attempts and outcomes.

### `clawvm_runtime/engine.py`

Purpose:
- Top-level runtime that ties together page table, selector, writeback, faults, and trace into a per-session engine.

Key structures:
- `ClawVMEngine` — orchestrates the full per-turn loop.

Key functions:
- `register_page`, `register_pages` — add pages to the session.
- `process_turn` — main loop: mark dirty → track tools → select representations → check demands/faults → handle lifecycle boundaries → log trace.
- `summary` — aggregate session metrics.

Important behavior:
- Pipeline order: candidate extraction → representation selection → demand checking → fault observation → lifecycle writeback → trace logging.

## OpenClaw Hooks

### `openclaw_hooks/clawvm_hook.py`

Purpose:
- Command hook handler for Claude Code. Reads hook event JSON from stdin, maintains ClawVM engine state, writes decision/feedback JSON to stdout.

Hook events handled:
- `SessionStart` — initialize or restore engine; re-establish bootstrap after compaction.
- `PreCompact` — flush dirty pages before compaction.
- `PreToolUse` — compute tool signature, detect duplicates, inject advisory context.
- `PostToolUse` — register evidence pages from tool results, mark plan dirty.
- `Stop` — persist engine snapshot.
- `SessionEnd` — final flush (on clear/logout), trace close, state dump.

Important behavior:
- State persisted per session under `.claude/clawvm/` as `.trace.jsonl`, `.snapshot.json`, and `.state.json`.
- Ships three named policies: retrieval_only, compaction_hybrid, clawvm.
- Policy configurable via `.claude/clawvm/policy.json`.

### `openclaw_hooks/install.py`

Purpose:
- Merge ClawVM hook configuration into a project's `.claude/settings.local.json`.

Key functions:
- `install` — resolve `__HOOK_PATH__` placeholders, append ClawVM hooks to each event without overwriting existing hooks.

Usage:
- `python3 install.py [project_dir]`

### `openclaw_hooks/settings.json`

Purpose:
- Hook registration template with `__HOOK_PATH__` placeholders resolved at install time.

## Workload Scripts

### `workloads/generate_runtime_traces.py`

Purpose:
- Drive the real ClawVMEngine through workload scenarios, producing JSONL traces identical to hook-produced output. Validates runtime correctness and enables comparison with Tier-2 simulation.

### `workloads/run_live_experiment.py`

Purpose:
- Run a live A/B experiment (ClawVM vs compaction_hybrid) over 20-30 tasks using real Claude Code sessions. Captures success, faults, latency, and cost.

### `workloads/overhead_bench.py`

Purpose:
- Microbenchmark for `process_turn()` per-turn latency and peak memory across scenarios with repeated trials.

### `workloads/adversarial_workloads.py`

Purpose:
- Stress-test ClawVM with adversarial scenarios: budget starvation, extreme churn (50 unique evidence pages), and cascade resets every 3 turns.

### `workloads/sensitivity_sweep.py`

Purpose:
- One-at-a-time parameter sweep (page count, compaction frequency, evidence token size) comparing ClawVM vs compaction_hybrid. Demonstrates robustness across parameter choices.

### `workloads/ablation_study.py`

Purpose:
- Additive and subtractive ablation over ClawVM features at multiple budgets. Shows each feature's marginal contribution and inter-feature compensation.

### `workloads/trace_collector.py`

Purpose:
- Collect ClawVM traces from a completed session and run replay analysis. Reads `.trace.jsonl`, `.snapshot.json`, and transcript to produce normalized events and metrics.

### `workloads/drive_workload.py`

Purpose:
- Drive a workload scenario against a live Claude Code instance via CLI. Interleaves prompts with lifecycle events (compaction, reset) and collects traces.

### `workloads/analyze_live_traces.py`

Purpose:
- Analyze collected live traces and produce a side-by-side comparison with synthetic Tier-2 results.

### `workloads/convert_transcripts.py`

Purpose:
- Convert real Claude Code session transcripts (`.jsonl` from `~/.claude/projects/`) into ClawVM workload specs compatible with `generate_runtime_traces.py`.

## Config/Schema Files

### `schemas/decision_trace.schema.json`

Purpose:
- Canonical event schema for normalized traces.

### `schemas/tool_simulator.schema.json`

Purpose:
- Deterministic tool-output map schema.

## Supporting Documentation

- `EXPERIMENTS.md`
- `replay_py/CLI_REFERENCE.md`
- `replay_py/STUDENT_RUNBOOK.md`
- `docs/*`
