# ClawVM Preliminary Experiment Report

Generated: 2026-04-10T23:39:40.088562+00:00
Output root: /Users/kane/Programming/MPI/clawvm/replay_py/examples/prelim_suite

## Tier-1 Gate Summary

- Total cases: 6
- Passed cases: 6
- Failed cases: 0
- All passed: True

## Tier-2 Aggregate Summary By Policy

| Policy | Runs | Avg Policy-Ctrl Faults | Avg Total Faults | Avg Thrash | Avg Dup. Tool | Avg Flush Miss | Avg Oracle Gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| clawvm | 24 | 0.000 | 0.500 | 0.0102 | 0.000 | 0.000 | 0.000 |
| compaction_hybrid | 24 | 2.708 | 3.208 | 0.0546 | 0.000 | 1.250 | 2.708 |
| lru | 24 | 0.000 | 0.500 | 0.0102 | 0.000 | 0.000 | 0.000 |
| oracle_h3 | 24 | 0.000 | 0.500 | 0.0102 | 0.000 | 0.000 | 0.000 |
| retrieval_only | 24 | 68.250 | 68.750 | 2.1947 | 27.000 | 6.250 | 68.250 |
| retrieval_only_cached | 24 | 11.250 | 11.750 | 0.2040 | 0.000 | 6.250 | 11.250 |

## Key Output Files

- Tier-1 report: `/Users/kane/Programming/MPI/clawvm/replay_py/examples/prelim_suite/tier1/tier1.report.json`
- Tier-2 summary JSON: `/Users/kane/Programming/MPI/clawvm/replay_py/examples/prelim_suite/tier2/results/tier2.summary.json`
- Tier-2 summary CSV: `/Users/kane/Programming/MPI/clawvm/replay_py/examples/prelim_suite/tier2/results/tier2.summary.csv`
- Tier-2 summary Markdown: `/Users/kane/Programming/MPI/clawvm/replay_py/examples/prelim_suite/tier2/results/tier2.summary.md`

## Recommended Next Runs

1. Add real OpenClaw traces via `discover_openclaw_state.py` + `ingest_openclaw.py` and run `run_replay.py`.
2. Add Mem2ActBench input and run `mem2act_adapter.py` + `run_replay.py` to sanity-check benchmark conversion path.
3. Sweep larger budget grids in Tier-2 (e.g., 140..500) and inspect oracle-gap curves in CSV output.

