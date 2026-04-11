# Paper Mapping: Claims to Artifact Evidence

This document maps paper-style claims to concrete artifact outputs.

## Claim Class A: Lifecycle Correctness

Claim examples:

- post-compaction invariants are enforceable
- dirty-state reset without commit is detectable
- unsafe writeback is rejected with reason codes

Evidence sources:

- Tier-1 reports:
  - `tier1.report.json`
  - per-case metrics and assertions

Primary fields:

- `faults_explicit.post_compaction_bootstrap_fault`
- `faults_explicit.flush_miss_fault`
- `writeback_rejected_total`
- `writeback_rejected_by_reason`

## Claim Class B: Working-Set Stability

Claim examples:

- reduced duplicate tool calls
- reduced refetch pressure
- lower thrash under same budgets

Evidence sources:

- Tier-2 summary CSV/JSON

Primary fields:

- `fault_duplicate_tool`
- `fault_refetch`
- `thrash_index`
- `total_faults`

## Claim Class C: Oracle Headroom

Claim examples:

- online policy near bounded oracle
- gap narrows under selected budgets

Evidence sources:

- Tier-2 rows including `oracle_h3`

Primary fields:

- `oracle_gap_faults`
- `oracle_gap_thrash`

## Claim Class D: Baseline Sensitivity

Claim examples:

- improvements hold under strict and optimistic retrieval assumptions

Evidence sources:

- Tier-2 results including both:
  - `retrieval_only`
  - `retrieval_only_cached`

Primary fields:

- all fault and thrash metrics grouped by policy.

## Claim Class E: Reproducibility

Claim examples:

- deterministic replay outputs
- deterministic synthetic workloads

Evidence sources:

- hash checks in reproducibility protocol
- stable manifests and summary regeneration

## Recommended Table Extraction

1. Use `summarize_for_paper.py` for reduction tables.
2. Keep a second table with raw averages from `tier2.summary.csv`.
3. Keep Tier-1 pass/fail table separate from optimization tables.

## Red Flags to Avoid in Writeup

1. Using only strict retrieval baseline without sensitivity disclosure.
2. Mixing Tier-1 synthetic fault injection with production-like traces as one metric.
3. Claiming model quality improvements from control-plane-only metrics.
