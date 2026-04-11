# ClawVM Replay (Python)

Deterministic replay utilities for ClawVM evaluation.

## Commands

- Ingest OpenClaw traces into normalized DecisionTrace JSONL:

```bash
python3 ingest_openclaw.py \
  --openclaw-root /path/to/openclaw/state \
  --out-events /tmp/trace.events.jsonl \
  --out-manifest /tmp/trace.manifest.json \
  --trace-id trace_demo_20260222
```

- Discover likely OpenClaw state roots:

```bash
python3 discover_openclaw_state.py --require-sessions --require-jsonl
```

- Auto-discover and ingest in one command:

```bash
python3 ingest_openclaw.py \
  --auto-discover \
  --search-root /path/to/candidate/root \
  --trace-id trace_demo_20260222 \
  --out-events /tmp/trace.events.jsonl \
  --out-manifest /tmp/trace.manifest.json
```

- Run replay metrics over normalized events:

```bash
python3 run_replay.py \
  --events /tmp/trace.events.jsonl \
  --out /tmp/trace.metrics.json
```

- Convert Mem2ActBench JSONL into replay skeleton traces:

```bash
python3 mem2act_adapter.py \
  --input /path/to/mem2act/tasks.jsonl \
  --out-prefix /tmp/mem2act_trace
```

- Generate and run Tier-1 lifecycle regression workloads:

```bash
python3 generate_tier1.py --out-dir /tmp/tier1 --trace-prefix trace_tier1
python3 run_tier1.py --traces-dir /tmp/tier1 --out-report /tmp/tier1.report.json --write-case-metrics
```

- Generate and run Tier-2 synthetic policy experiments:

```bash
python3 generate_tier2.py --out-dir /tmp/tier2_workloads
python3 run_tier2.py --workloads-dir /tmp/tier2_workloads --out-dir /tmp/tier2_results
```

- Run full preliminary suite:

```bash
python3 run_preliminary_suite.py --out-root /tmp/prelim_suite
```

- Compute paper-ready percentage reductions from Tier-2 CSV:

```bash
python3 summarize_for_paper.py \
  --csv /tmp/prelim_suite/tier2/results/tier2.summary.csv \
  --out-json /tmp/prelim_suite/tier2/results/paper.summary.json \
  --out-md /tmp/prelim_suite/tier2/results/paper.summary.md
```

## Notes

- No third-party dependencies required.
- Ingestion reads both `sessions.json` (metadata) and transcript `*.jsonl` files.
- Discovery scores roots by `(sessions.json count, jsonl count)` and can select the best candidate automatically.
- Event IDs are deterministic hashes, so repeated ingests over identical input produce byte-identical event logs.
- Ingestion is schema-tolerant and keeps source records under `raw` in each normalized event.
- Replay computes deterministic fault/thrash summaries and tracks rejected writebacks by reason code.
- Tier-2 includes two retrieval baselines:
`retrieval_only` (pointer does not resolve evidence payload) and
`retrieval_only_cached` (pointer resolves evidence payload).

## Documentation

- Full docs index: `../docs/INDEX.md`
- Top-level execution guide: `../EXPERIMENTS.md`
- CLI reference: `./CLI_REFERENCE.md`
- Student runbook: `./STUDENT_RUNBOOK.md`
- Architecture: `../docs/ARCHITECTURE.md`
- Data model: `../docs/DATA_MODEL.md`
- Pipelines: `../docs/PIPELINES.md`
- Policies: `../docs/POLICIES.md`
- Metrics: `../docs/METRICS.md`
- Assumptions: `../docs/ASSUMPTIONS.md`
- Glossary: `../docs/GLOSSARY.md`
- Troubleshooting: `../docs/TROUBLESHOOTING.md`
