# Contributing to the Artifact

This document describes how to safely modify and extend the artifact.

## Principles

1. Preserve deterministic behavior by default.
2. Prefer explicit config knobs over hidden behavior.
3. Keep baseline semantics transparent and documented.
4. Add tests/checks whenever behavior changes affect outputs.

## Adding a New Tier-1 Scenario

1. Add scenario builder in `replay_py/clawvm_replay/tier1.py`.
2. Register in `SCENARIOS` map.
3. Add expected checks to scenario assertion payload.
4. Regenerate and run Tier-1.
5. Update docs in `docs/WORKLOADS.md` and `EXPERIMENTS.md`.

## Adding a New Tier-2 Policy

1. Add policy entry in `tier2.py` `POLICIES`.
2. Keep policy knobs explicit.
3. Run Tier-2 across all workloads and default budgets.
4. Document semantics in `docs/POLICIES.md`.

## Adding a New Tier-2 Workload

1. Create new scenario function in `tier2.py`.
2. Register in `generate_tier2_workloads`.
3. Generate workloads and run full sweep.
4. Update `docs/WORKLOADS.md` with stress intent and expected signals.

## Updating Normalization Heuristics

1. Modify `normalize.py` field extraction logic conservatively.
2. Preserve raw source rows in output.
3. Validate on sample inputs and at least one custom input.
4. Update `docs/SCHEMA_GUIDE.md` and `docs/DATA_MODEL.md` if output shape changes.

## Result Integrity Rules

1. Do not hand-edit generated outputs.
2. Keep run manifests for every shared result set.
3. Separate synthetic and real-trace analyses in reports.

## Documentation Requirements for Any Change

1. Update at least one of:
   - `docs/ARCHITECTURE.md`
   - `docs/DATA_MODEL.md`
   - `docs/POLICIES.md`
   - `docs/METRICS.md`
2. If CLI changes, update `replay_py/CLI_REFERENCE.md`.
3. If workflow changes, update `EXPERIMENTS.md` and `STUDENT_RUNBOOK.md`.
