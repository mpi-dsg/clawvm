# ClawVM Artifact Experiments Guide

This document is the primary execution guide for the ClawVM replay-first artifact.
It is written so a new student can run preliminary experiments without prior project context.
For full technical detail and subsystem documentation, see `docs/INDEX.md`.

## 1. Goals of This Artifact

The artifact provides deterministic, replayable evaluation surfaces for a gateway-level memory-control plane:

- Tier-1 lifecycle correctness gates (must-pass contract tests).
- Tier-2 synthetic policy comparisons under budget pressure.
- OpenClaw trace ingestion and replay metrics for real gateway logs when available.
- Mem2ActBench adapter path for benchmark-derived traces.

The design target is:

1. Reproducibility: identical inputs produce byte-identical event traces.
2. Observability: faults are explicit and machine-countable.
3. Iteration speed: no external dependencies beyond Python 3.

## 2. Environment and Prerequisites

- OS: macOS/Linux (tested on macOS).
- Python: `python3` available on PATH.
- No third-party Python packages required.

Workspace root assumed in examples below:

```bash
cd replay_py
```

## 3. Quickstart (15 minutes)

Run the full preliminary suite:

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/prelim_$(date +%Y%m%d_%H%M%S) \
  --budgets 180,240 \
  --policies retrieval_only,retrieval_only_cached,compaction_hybrid,lru,clawvm,oracle_h3
```

Expected terminal summary:

- Tier-1 generation and pass report.
- Tier-2 workload generation and policy sweep summary.
- Final report path and manifest path.

Primary output files:

- `.../preliminary.report.md`
- `.../suite.manifest.json`
- `.../tier1/tier1.report.json`
- `.../tier2/results/tier2.summary.{json,csv,md}`

## 4. Track A: Tier-1 Lifecycle Gates

Tier-1 scenarios are deterministic regression tests for lifecycle failures:

- post-compaction bootstrap fault visibility
- reset dirty-page flush miss
- threshold jump race
- silent recall visibility
- unsafe persistence rejection
- evidence churn duplicate-tool detection

### 4.1 Generate Tier-1 traces

```bash
python3 generate_tier1.py \
  --out-dir ./runs/tier1_demo \
  --trace-prefix trace_tier1_demo
```

Outputs:

- `./runs/tier1_demo/*.events.jsonl`
- `./runs/tier1_demo/*.assertions.json`
- `./runs/tier1_demo/*.manifest.json`
- `./runs/tier1_demo/tier1.index.json`

### 4.2 Execute Tier-1 assertions

```bash
python3 run_tier1.py \
  --traces-dir ./runs/tier1_demo \
  --out-report ./runs/tier1_demo/tier1.report.json \
  --write-case-metrics
```

Pass/fail behavior:

- Exit code `0`: all cases passed.
- Exit code `1`: at least one case failed.

Read report:

```bash
cat ./runs/tier1_demo/tier1.report.json
```

Interpretation:

- `all_passed=true` is a gate before larger sweeps.
- Failing Tier-1 indicates broken lifecycle semantics or metric regressions.

## 5. Track B: Tier-2 Synthetic Policy Experiments

Tier-2 compares policies under deterministic workloads and budgets.

Policies currently supported:

- `retrieval_only`
- `retrieval_only_cached`
- `compaction_hybrid`
- `lru`
- `clawvm`
- `oracle_h3`

Interpretation:

- `retrieval_only`: pointer metadata does not resolve evidence payload (strict baseline; likely refetch-heavy).
- `retrieval_only_cached`: pointer metadata resolves evidence payload via cache/artifact store (optimistic baseline).
- `lru`: pure recency-based upgrade scoring with all other ClawVM features enabled. Isolates the contribution of utility scoring vs. simple recency-based eviction.

Workload families:

- `tier2_interruption_heavy`
- `tier2_evidence_heavy`
- `tier2_lifecycle_torture`
- `tier2_multisession_interference`

### 5.1 Generate Tier-2 workload specs

```bash
python3 generate_tier2.py --out-dir ./runs/tier2_workloads
```

Outputs:

- `./runs/tier2_workloads/*.workload.json`
- `./runs/tier2_workloads/tier2.index.json`

### 5.2 Run policy sweeps

```bash
python3 run_tier2.py \
  --workloads-dir ./runs/tier2_workloads \
  --out-dir ./runs/tier2_results \
  --budget 180 --budget 240 --budget 300 \
  --policy retrieval_only \
  --policy retrieval_only_cached \
  --policy compaction_hybrid \
  --policy clawvm \
  --policy lru \
  --policy oracle_h3
```

Optional verbose logs:

```bash
python3 run_tier2.py \
  --workloads-dir ./runs/tier2_workloads \
  --out-dir ./runs/tier2_results_verbose \
  --write-run-logs
```

### 5.3 Tier-2 outputs

- Per-run metrics:
  - `./runs/tier2_results/<workload_id>/<policy>__budget<value>.metrics.json`
- Global summaries:
  - `./runs/tier2_results/tier2.summary.json`
  - `./runs/tier2_results/tier2.summary.csv`
  - `./runs/tier2_results/tier2.summary.md`

### 5.4 Key Tier-2 metrics

From `tier2.summary.csv`:

- `total_faults`
- `fault_duplicate_tool`
- `fault_flush_miss`
- `fault_pinned_invariant`
- `thrash_index`
- `oracle_gap_faults`

Interpretation:

- Lower `total_faults` and `thrash_index` is better.
- Lower `oracle_gap_faults` indicates closer-to-oracle online policy quality.
- `fault_duplicate_tool` and `fault_flush_miss` directly map to paper claims.

## 6. Track C: Real OpenClaw Trace Replay (When Available)

The 12 real-session traces used in the paper (Section 5.3, RQ3) were converted
from private Claude Code transcripts that cannot be redistributed. To
reproduce RQ3, point `convert_transcripts.py` at your own session transcripts.
Lifecycle boundaries (compaction, reset) are heuristically injected because
real transcripts do not expose harness-level lifecycle metadata.

### 6.1 Discover candidate OpenClaw roots

```bash
python3 discover_openclaw_state.py --require-sessions --require-jsonl
```

If needed, constrain search:

```bash
python3 discover_openclaw_state.py \
  --search-root /path/to/openclaw/state \
  --require-sessions --require-jsonl
```

### 6.2 Ingest traces

Explicit root:

```bash
python3 ingest_openclaw.py \
  --openclaw-root /path/to/openclaw/state \
  --trace-id trace_real_001 \
  --out-events ./runs/real/trace_real_001.events.jsonl \
  --out-manifest ./runs/real/trace_real_001.manifest.json
```

Auto-discovery:

```bash
python3 ingest_openclaw.py \
  --auto-discover \
  --search-root /path/to/openclaw/state \
  --trace-id trace_real_001 \
  --out-events ./runs/real/trace_real_001.events.jsonl \
  --out-manifest ./runs/real/trace_real_001.manifest.json
```

### 6.3 Replay metrics over ingested events

```bash
python3 run_replay.py \
  --events ./runs/real/trace_real_001.events.jsonl \
  --out ./runs/real/trace_real_001.metrics.json
```

## 7. Track D: Mem2ActBench Adapter Path

Converts benchmark-style task JSONL into replay skeleton traces.

```bash
python3 mem2act_adapter.py \
  --input /path/to/mem2act/tasks.jsonl \
  --out-prefix ./runs/mem2act/trace_mem2act_001 \
  --trace-id trace_mem2act_001
```

Run replay metrics:

```bash
python3 run_replay.py \
  --events ./runs/mem2act/trace_mem2act_001.events.jsonl \
  --out ./runs/mem2act/trace_mem2act_001.metrics.json
```

## 8. One-Command Preliminary Suite (Recommended)

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/prelim_suite \
  --budgets 180,240,300 \
  --policies retrieval_only,retrieval_only_cached,compaction_hybrid,lru,clawvm,oracle_h3
```

Add per-turn logs:

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/prelim_suite_verbose \
  --write-run-logs
```

Expected outputs:

- `./runs/prelim_suite/preliminary.report.md`
- `./runs/prelim_suite/suite.manifest.json`
- `./runs/prelim_suite/tier1/*`
- `./runs/prelim_suite/tier2/workloads/*`
- `./runs/prelim_suite/tier2/results/*`

## 9. Reproducibility Checks

### 9.1 Deterministic trace generation check

```bash
python3 generate_tier1.py --out-dir ./runs/det_a --trace-prefix trace_det
python3 generate_tier1.py --out-dir ./runs/det_b --trace-prefix trace_det
shasum -a 256 ./runs/det_a/*.events.jsonl ./runs/det_b/*.events.jsonl
```

Expected: matching hashes per corresponding file.

### 9.2 Deterministic ingestion check

```bash
python3 ingest_openclaw.py \
  --openclaw-root ./examples/openclaw_sample \
  --trace-id trace_det_ingest \
  --out-events ./runs/det_ingest_a.events.jsonl \
  --out-manifest ./runs/det_ingest_a.manifest.json

python3 ingest_openclaw.py \
  --openclaw-root ./examples/openclaw_sample \
  --trace-id trace_det_ingest \
  --out-events ./runs/det_ingest_b.events.jsonl \
  --out-manifest ./runs/det_ingest_b.manifest.json

shasum -a 256 ./runs/det_ingest_a.events.jsonl ./runs/det_ingest_b.events.jsonl
```

Expected: identical hashes.

## 10. How to Read Results for the Paper

### 10.1 Tier-1 acceptance criteria

All of the following should hold before reporting broader numbers:

1. `all_passed=true` in Tier-1 report.
2. Unsafe writeback rejection reason codes visible.
3. Post-compaction bootstrap and reset flush misses observable where injected.

### 10.2 Tier-2 preliminary evidence

In `tier2.summary.csv`:

1. Compare `clawvm` vs `compaction_hybrid` plus both retrieval variants (`retrieval_only`, `retrieval_only_cached`) by budget.
2. Compute relative reductions in:
   - `total_faults`
   - `fault_duplicate_tool`
   - `fault_flush_miss`
3. Use `oracle_gap_faults` as headroom indicator.

### 10.3 Suggested initial figures

From CSV and summary JSON:

1. Faults vs budget (line plot) by policy.
2. Thrash vs budget by policy.
3. Duplicate-tool and flush-miss breakdown (stacked bars).
4. Oracle gap vs budget.

### 10.4 Auto-generate paper reduction tables

```bash
python3 summarize_for_paper.py \
  --csv ./runs/prelim_suite/tier2/results/tier2.summary.csv \
  --out-json ./runs/prelim_suite/tier2/results/paper.summary.json \
  --out-md ./runs/prelim_suite/tier2/results/paper.summary.md
```

This script computes average reductions of `clawvm` against selected baselines for:

- `total_faults`
- `fault_duplicate_tool`
- `fault_flush_miss`
- `thrash_index`

## 11. Troubleshooting

### Problem: `tier1: no *.assertions.json files found`

Cause: running `run_tier1.py` before `generate_tier1.py`.

Fix:

1. Generate Tier-1 traces first.
2. Re-run `run_tier1.py` with the correct directory.

### Problem: `auto-discover found no root with both sessions.json and jsonl transcripts`

Cause: no OpenClaw state on machine or wrong search roots.

Fix:

1. Use `discover_openclaw_state.py --search-root <path>`.
2. Provide `--openclaw-root` explicitly if known.

### Problem: very high retrieval-only fault counts

Cause: retrieval baseline models pointer-only evidence as non-resolving payload and refetches tools.

Fix:

1. This is expected in current synthetic assumptions.
2. If needed, adjust policy assumptions in `clawvm_replay/tier2.py`.

## 12. Student Handoff Plan (3-Day Sprint)

### Day 1

1. Run preliminary suite and verify all outputs.
2. Validate Tier-1 pass gate.
3. Reproduce Tier-2 summary CSV and Markdown.

### Day 2

1. Sweep larger budget grid (example `140,180,220,260,300,380,460`).
2. Export figures from CSV.
3. Perform policy ablations (drop one policy at a time).

### Day 3

1. Add benchmark-derived traces (Mem2Act adapter).
2. If available, ingest real OpenClaw traces.
3. Assemble paper table drafts with reproducibility notes.

## 13. Source Pointers

Core code lives under:

- `replay_py/clawvm_replay/`

CLI entrypoints:

- `replay_py/discover_openclaw_state.py`
- `replay_py/ingest_openclaw.py`
- `replay_py/run_replay.py`
- `replay_py/mem2act_adapter.py`
- `replay_py/generate_tier1.py`
- `replay_py/run_tier1.py`
- `replay_py/generate_tier2.py`
- `replay_py/run_tier2.py`
- `replay_py/run_preliminary_suite.py`
