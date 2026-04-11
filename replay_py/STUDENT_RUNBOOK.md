# Student Runbook (Operational)

Use this runbook if you are new to the repository and need to produce preliminary experiment results quickly.
If you need detailed semantics/background while executing, use `../docs/INDEX.md`.

## Step 0: Validate environment

```bash
python3 --version
python3 -m py_compile ./clawvm_replay/*.py *.py
```

Expected:

- Python available.
- No compile errors.

## Step 1: Execute one-command suite

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/student_prelim \
  --budgets 180,240 \
  --policies retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
```

Expected:

- Tier-1 generated and passed.
- Tier-2 generated and summarized.
- Final report written.

Check outputs:

```bash
cat ./runs/student_prelim/preliminary.report.md
cat ./runs/student_prelim/tier1/tier1.report.json
head -n 20 ./runs/student_prelim/tier2/results/tier2.summary.csv
```

Equivalent Make target:

```bash
make prelim OUT=./runs/student_prelim BUDGETS=180,240 POLICIES=retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
```

## Step 2: Expand budget sweep

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/student_budget_sweep \
  --budgets 140,180,220,260,300,340,420 \
  --policies retrieval_only,retrieval_only_cached,compaction_hybrid,clawvm,oracle_h3
```

Inspect CSV:

```bash
head -n 40 ./runs/student_budget_sweep/tier2/results/tier2.summary.csv
```

Generate paper-style reduction summary:

```bash
python3 summarize_for_paper.py \
  --csv ./runs/student_budget_sweep/tier2/results/tier2.summary.csv \
  --out-json ./runs/student_budget_sweep/tier2/results/paper.summary.json \
  --out-md ./runs/student_budget_sweep/tier2/results/paper.summary.md
```

## Step 3: Turn on per-turn logs for debugging

```bash
python3 run_preliminary_suite.py \
  --out-root ./runs/student_debug \
  --write-run-logs
```

Inspect a run log:

```bash
head -n 20 ./runs/student_debug/tier2/results/tier2_evidence_heavy/retrieval_only__budget180.runlog.jsonl
```

## Step 4: Optional real trace ingestion

If real OpenClaw traces exist:

```bash
python3 discover_openclaw_state.py --require-sessions --require-jsonl
python3 ingest_openclaw.py --openclaw-root /path/to/state --trace-id trace_real_1 --out-events ./runs/real.events.jsonl --out-manifest ./runs/real.manifest.json
python3 run_replay.py --events ./runs/real.events.jsonl --out ./runs/real.metrics.json
```

## Step 5: Optional Mem2Act adapter test

```bash
python3 mem2act_adapter.py --input ./examples/mem2act_sample/tasks.jsonl --out-prefix ./runs/mem2act_demo --trace-id trace_mem2act_demo
python3 run_replay.py --events ./runs/mem2act_demo.events.jsonl --out ./runs/mem2act_demo.metrics.json
```

## Validation checklist before sharing numbers

1. Tier-1 report has `all_passed=true`.
2. Tier-2 summary exists in JSON, CSV, and Markdown.
3. Command lines used are recorded in a notes file.
4. If using real traces, manifest files are archived with the run.
