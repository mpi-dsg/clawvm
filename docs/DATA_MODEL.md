# Data Model

This document defines all major data entities used by the artifact.

## 1. DecisionTrace Event (Normalized)

Core fields:

- `trace_id`: experiment trace identifier.
- `session_id`: session identity.
- `event_id`: deterministic hash ID.
- `event_type`: lifecycle/recall/tool/model/writeback/fault stage.
- `ts`: ISO timestamp.
- `turn_index`: turn index in session.

Optional payloads:

- `budget`
- `selection`
- `tool`
- `recall`
- `writeback`
- `fault`
- `session_metadata`
- `raw`

Schema reference:
- `schemas/decision_trace.schema.json`

## 2. Session Metadata (Ingestion)

Source:
- `sessions.json`

Captured fields may include:

- `createdAt`
- `updatedAt`
- `lastFlushAt`
- token counters (`tokenCount`, `totalTokens`, variants)

Metadata is attached per normalized event where session ID matches.

## 3. Replay Metrics Output

Produced by:
- `run_replay.py`

Fields include:

- `event_count`
- `session_count`
- `faults_explicit`
- `faults_heuristic`
- `writeback_rejected_total`
- `writeback_rejected_by_reason`
- `total_faults`
- `thrash_index`

## 4. Tier-1 Scenario Artifacts

Per scenario files:

- `<trace>.events.jsonl`
- `<trace>.assertions.json`
- `<trace>.manifest.json`

Index file:

- `tier1.index.json`

Assertion shape:

- `trace_id`
- `checks[]` with:
  - `path`
  - `op`
  - `value`
  - `description`

## 5. Tier-1 Report

Produced by:
- `run_tier1.py`

Fields:

- `total_cases`
- `passed_cases`
- `failed_cases`
- `all_passed`
- `cases[]`:
  - per-check evaluation
  - minimal summary metrics

## 6. Tier-2 Workload Spec

Produced by:
- `generate_tier2.py`

Top-level:

- `workload_id`
- `description`
- `sessions[]`

Session:

- `session_id`
- `pages[]`
- `turns[]`

Page fields:

- `page_id`
- `type`
- `pin_class`
- `min_repr`
- token costs per representation
- `base_utility`
- `recompute_cost`
- optional `tool_signature`

Turn fields:

- `turn_index`
- `demands[]` (`page_id`, `required_repr`)
- `dirty_pages[]`
- `lifecycle` (`compaction`, `reset`)
- optional `recall`

## 7. Tier-2 Run Outputs

Per run:

- `<workload>/<policy>__budget<value>.metrics.json`
- optional `<workload>/<policy>__budget<value>.runlog.jsonl`

Global summary:

- `tier2.summary.json`
- `tier2.summary.csv`
- `tier2.summary.md`

## 8. Suite Outputs

Produced by:
- `run_preliminary_suite.py`

Files:

- `suite.manifest.json`
- `preliminary.report.md`
- subdirectories for Tier-1 and Tier-2 outputs

## 9. Paper Summary Outputs

Produced by:
- `summarize_for_paper.py`

Files:

- `paper.summary.json`
- `paper.summary.md`

Contains:

- target policy
- baselines
- average metric reductions
