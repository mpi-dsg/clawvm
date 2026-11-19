# Pipelines

This document provides canonical command pipelines for every artifact workflow.

## Working Directory

```bash
cd replay_py
```

## Pipeline A: One-Command Evaluation Suite

```bash
python3 run_evaluation_suite.py \
  --out-root ./runs/evaluation_suite \
  --budgets 180,240 \
  --policies retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
```

Outputs:

- `./runs/evaluation_suite/evaluation.report.md`
- `./runs/evaluation_suite/suite.manifest.json`
- full Tier-1/Tier-2 trees

## Pipeline B: Tier-1 Gate Only

```bash
python3 generate_tier1.py --out-dir ./runs/tier1 --trace-prefix trace_tier1
python3 run_tier1.py --traces-dir ./runs/tier1 --out-report ./runs/tier1/tier1.report.json --write-case-metrics
```

Exit code contract:

- `0` all pass
- `1` at least one failed case

## Pipeline C: Tier-2 Sweep Only

```bash
python3 generate_tier2.py --out-dir ./runs/tier2/workloads
python3 run_tier2.py \
  --workloads-dir ./runs/tier2/workloads \
  --out-dir ./runs/tier2/results \
  --budget 140 --budget 180 --budget 220 --budget 260 --budget 320 \
  --policy retrieval_only \
  --policy retrieval_only_cached \
  --policy compaction_hybrid \
  --policy clawvm \
  --policy oracle_h3
```

Optional:

```bash
python3 run_tier2.py --workloads-dir ./runs/tier2/workloads --out-dir ./runs/tier2/results_verbose --write-run-logs
```

## Pipeline D: Real OpenClaw Trace Ingestion + Replay

```bash
python3 discover_openclaw_state.py --require-sessions --require-jsonl
```

```bash
python3 ingest_openclaw.py \
  --openclaw-root /path/to/openclaw/state \
  --trace-id trace_real_001 \
  --out-events ./runs/real/trace_real_001.events.jsonl \
  --out-manifest ./runs/real/trace_real_001.manifest.json
```

```bash
python3 run_replay.py \
  --events ./runs/real/trace_real_001.events.jsonl \
  --out ./runs/real/trace_real_001.metrics.json
```

## Pipeline E: Mem2Act Adapter + Replay

```bash
python3 mem2act_adapter.py \
  --input /path/to/mem2act/tasks.jsonl \
  --out-prefix ./runs/mem2act/trace_mem2act_001 \
  --trace-id trace_mem2act_001
```

```bash
python3 run_replay.py \
  --events ./runs/mem2act/trace_mem2act_001.events.jsonl \
  --out ./runs/mem2act/trace_mem2act_001.metrics.json
```

## Pipeline F: Paper Table Generation

```bash
python3 summarize_for_paper.py \
  --csv ./runs/evaluation_suite/tier2/results/tier2.summary.csv \
  --target-policy clawvm \
  --baselines compaction_hybrid,retrieval_only,retrieval_only_cached \
  --out-json ./runs/evaluation_suite/tier2/results/paper.summary.json \
  --out-md ./runs/evaluation_suite/tier2/results/paper.summary.md
```

## Pipeline G: Makefile Shortcuts

```bash
make suite OUT=./runs/suite_make BUDGETS=180,240 POLICIES=retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
make tier1 OUT=./runs/tier1_make
make tier2 OUT=./runs/tier2_make
make discover
```

## Pipeline H: Determinism Verification

```bash
python3 generate_tier1.py --out-dir ./runs/det_a --trace-prefix trace_det
python3 generate_tier1.py --out-dir ./runs/det_b --trace-prefix trace_det
shasum -a 256 ./runs/det_a/*.events.jsonl ./runs/det_b/*.events.jsonl
```

```bash
python3 ingest_openclaw.py --openclaw-root ./examples/openclaw_sample --trace-id trace_det --out-events ./runs/det_ingest_a.events.jsonl --out-manifest ./runs/det_ingest_a.manifest.json
python3 ingest_openclaw.py --openclaw-root ./examples/openclaw_sample --trace-id trace_det --out-events ./runs/det_ingest_b.events.jsonl --out-manifest ./runs/det_ingest_b.manifest.json
shasum -a 256 ./runs/det_ingest_a.events.jsonl ./runs/det_ingest_b.events.jsonl
```
