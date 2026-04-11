# Policies and Baselines

This document defines the exact policy semantics used in Tier-2 simulation.

## Policy Table

Defined in:
- `replay_py/clawvm_replay/tier2.py`

Policies:

1. `retrieval_only`
2. `retrieval_only_cached`
3. `compaction_hybrid`
4. `clawvm`
5. `oracle_h3`

## Knobs

Common knobs:

- `auto_pin_hard`
- `prefetch_pointer`
- `writeback_compaction`
- `writeback_reset`
- `upgrade_mode`
- `pointer_resolves_evidence`
- `multisession_budget_scale`
- `horizon` (oracle only)

## Semantics by Policy

### `retrieval_only`

Assumptions:

- No hard auto-pin.
- No pointer prefetch.
- No writeback on compaction or reset.
- No upgrades beyond initial minima.
- Pointer for evidence does not resolve payload (`pointer_resolves_evidence=false`).

Interpretation:

- Strict retrieval-only baseline with high refetch risk.
- Useful as lower-bound control for fault pressure.

### `retrieval_only_cached`

Assumptions:

- Same as `retrieval_only`, except evidence pointer resolves payload.

Interpretation:

- Optimistic retrieval-only baseline with cache/artifact backplane support.
- Use as sensitivity test for pointer semantics.

### `compaction_hybrid`

Assumptions:

- No hard auto-pin.
- Pointer prefetch enabled.
- Writeback at compaction only.
- Recency-weighted upgrades.

Interpretation:

- Operator-tuned baseline with partial lifecycle support.

### `clawvm`

Assumptions:

- Hard auto-pin enabled.
- Pointer prefetch enabled.
- Writeback on compaction and reset.
- ClawVM utility-based upgrades.
- Pointer resolves evidence.

Interpretation:

- Target online policy.

### `oracle_h3`

Assumptions:

- Same lifecycle semantics as `clawvm`.
- Upgrade score includes bounded future demand (`horizon=3`).

Interpretation:

- Offline-stronger reference for oracle-gap estimation.

## Baseline Reporting Guidance

For paper fairness:

1. Report `compaction_hybrid` as primary baseline.
2. Report both `retrieval_only` and `retrieval_only_cached` as sensitivity bounds.
3. Avoid presenting strict retrieval-only as sole baseline.
4. Always disclose pointer semantics in evaluation text.

## When to Modify Policy Knobs

Change knobs only when:

1. Matching a specific baseline definition from prior work.
2. Performing a documented ablation study.
3. Validating sensitivity to infrastructure assumptions.

If changed:

1. Save policy config snapshots in run manifest.
2. Document rationale in experiment notes.
3. Re-run full budget sweep for comparability.
