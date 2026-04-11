# Outputs and File Layout

This document describes all generated files and expected contents.

## 1. Normalized Replay Outputs

Produced by:
- `ingest_openclaw.py`

Files:

- `<trace>.events.jsonl`
  - one normalized DecisionTrace event per line.
- `<trace>.manifest.json`
  - source paths, event/session counts, parse/skip counters.

## 2. Replay Metrics Output

Produced by:
- `run_replay.py`

Files:

- `<trace>.metrics.json`

Contains:

- fault totals
- thrash index
- writeback rejection stats

## 3. Tier-1 Output Tree

Produced by:
- `generate_tier1.py`
- `run_tier1.py`

Files:

- `<trace>.events.jsonl`
- `<trace>.assertions.json`
- `<trace>.manifest.json`
- optional `<trace>.metrics.json`
- `tier1.index.json`
- `tier1.report.json`

## 4. Tier-2 Output Tree

Produced by:
- `generate_tier2.py`
- `run_tier2.py`

Workload specs:

- `<workload>.workload.json`
- `tier2.index.json`

Per run metrics:

- `<workload>/<policy>__budget<value>.metrics.json`

Optional turn logs:

- `<workload>/<policy>__budget<value>.runlog.jsonl`

Global summaries:

- `tier2.summary.json`
- `tier2.summary.csv`
- `tier2.summary.md`

## 5. Suite Output Tree

Produced by:
- `run_preliminary_suite.py`

Files:

- `suite.manifest.json`
- `preliminary.report.md`
- nested Tier-1 and Tier-2 trees under output root

## 6. Paper Summary Outputs

Produced by:
- `summarize_for_paper.py`

Files:

- `paper.summary.json`
- `paper.summary.md`

## 7. Naming Conventions

- Policy/budget metric files use `policy__budget<value>.metrics.json`.
- Trace files use stable trace IDs as filename prefix.
- Synthetic workload specs use `<workload_id>.workload.json`.

## 8. Output Validation Checklist

1. Every generated trace has matching manifest.
2. Every Tier-1 scenario has assertion file.
3. Tier-1 report exists and is parseable JSON.
4. Tier-2 summary exists in JSON/CSV/MD forms.
5. Suite report references existing files.
