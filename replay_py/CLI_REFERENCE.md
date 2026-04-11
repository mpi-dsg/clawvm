# ClawVM Replay CLI Reference

This document is a command-by-command reference.

## discover_openclaw_state.py

Purpose: find likely OpenClaw state roots.

```bash
python3 discover_openclaw_state.py [options]
```

Options:

- `--search-root <path>` (repeatable)
- `--max-depth <int>`
- `--sample-limit <int>`
- `--require-sessions`
- `--require-jsonl`
- `--best-only`
- `--out <json path>`

## ingest_openclaw.py

Purpose: normalize OpenClaw traces into DecisionTrace JSONL.

```bash
python3 ingest_openclaw.py [options]
```

Options:

- `--openclaw-root <path>`
- `--auto-discover`
- `--search-root <path>` (repeatable, with `--auto-discover`)
- `--max-discovery-depth <int>`
- `--trace-id <id>` (required)
- `--out-events <path>` (required)
- `--out-manifest <path>` (required)

## run_replay.py

Purpose: compute deterministic replay fault/thrash summaries.

```bash
python3 run_replay.py --events <events.jsonl> --out <metrics.json>
```

## mem2act_adapter.py

Purpose: convert Mem2Act task JSONL into replay skeleton traces.

```bash
python3 mem2act_adapter.py --input <tasks.jsonl> --out-prefix <path-prefix> [--trace-id <id>]
```

## generate_tier1.py

Purpose: generate deterministic Tier-1 regression traces.

```bash
python3 generate_tier1.py --out-dir <dir> [--trace-prefix <prefix>] [--scenario <name> ...]
```

Scenario names:

- `post_compaction_bootstrap`
- `reset_dirty_flush_miss`
- `threshold_jump_race`
- `silent_recall_visibility`
- `unsafe_persistence_rejection`
- `evidence_churn_duplicate_tool`

## run_tier1.py

Purpose: execute Tier-1 assertions and gate pass/fail.

```bash
python3 run_tier1.py --traces-dir <dir> --out-report <report.json> [--write-case-metrics]
```

Exit codes:

- `0`: all assertions passed
- `1`: one or more assertions failed

## generate_tier2.py

Purpose: generate Tier-2 synthetic workloads.

```bash
python3 generate_tier2.py --out-dir <dir> [--scenario <name> ...]
```

Scenario names:

- `interruption_heavy`
- `evidence_heavy`
- `lifecycle_torture`
- `multisession_interference`

## run_tier2.py

Purpose: run policy/budget sweep on Tier-2 workloads.

```bash
python3 run_tier2.py \
  --workloads-dir <dir> \
  --out-dir <dir> \
  [--budget <int> ...] \
  [--policy <name> ...] \
  [--write-run-logs]
```

Notable policy names:

- `retrieval_only`
- `retrieval_only_cached`
- `compaction_hybrid`
- `clawvm`
- `oracle_h3`

Defaults:

- Budgets: from module defaults.
- Policies: all defined policies.

## run_preliminary_suite.py

Purpose: run full preliminary suite (Tier-1 + Tier-2).

```bash
python3 run_preliminary_suite.py \
  --out-root <dir> \
  [--budgets 180,240,300] \
  [--policies retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3] \
  [--write-run-logs]
```

## summarize_for_paper.py

Purpose: transform `tier2.summary.csv` into paper-friendly reduction tables.

```bash
python3 summarize_for_paper.py \
  --csv <tier2.summary.csv> \
  --target-policy clawvm \
  --baselines compaction_hybrid,retrieval_only,retrieval_only_cached \
  --out-json <paper.summary.json> \
  --out-md <paper.summary.md>
```

## Makefile shortcuts

Purpose: reduce command friction for repeated runs.

```bash
make prelim OUT=./runs/prelim_make BUDGETS=180,240 POLICIES=retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
make tier1 OUT=./runs/tier1_make
make tier2 OUT=./runs/tier2_make
make discover
```
