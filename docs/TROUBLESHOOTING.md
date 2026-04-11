# Troubleshooting

This guide lists common failures and corrective actions.

## 1. `tier1: no *.assertions.json files found`

Cause:
- `run_tier1.py` called before `generate_tier1.py`.

Fix:
1. Generate Tier-1 traces.
2. Re-run with correct `--traces-dir`.

## 2. `auto-discover found no root with both sessions.json and jsonl transcripts`

Cause:
- No OpenClaw state on machine.
- Wrong discovery roots.

Fix:
1. Run with explicit `--search-root`.
2. Provide `--openclaw-root` directly.

## 3. `unknown policies` in `run_tier2.py`

Cause:
- Typo in `--policy`.

Fix:
1. Use policy names from `docs/POLICIES.md`.
2. Omit `--policy` to use defaults.

## 4. `unknown scenarios` in generators

Cause:
- Bad `--scenario` value.

Fix:
1. Check allowed names in `CLI_REFERENCE.md`.
2. Run without `--scenario` to generate all.

## 5. Missing output summary files after run

Cause:
- Early command failure.
- Wrong output path inspected.

Fix:
1. Re-run command and inspect terminal path outputs.
2. Verify write permissions on output root.

## 6. CSV appears empty

Cause:
- No workloads discovered.
- No policies selected.

Fix:
1. Ensure `generate_tier2.py` outputs are present.
2. Re-run `run_tier2.py` with explicit budgets/policies.

## 7. Unexpectedly huge retrieval-only fault counts

Cause:
- Strict retrieval baseline semantics (`pointer_resolves_evidence=false`).

Fix:
1. Compare with `retrieval_only_cached` to bound sensitivity.
2. Document which variant is used in claims.

## 8. Tier-1 fails unexpectedly

Cause:
- Regression in metric logic or scenario definitions.

Fix:
1. Inspect `tier1.report.json` failing checks.
2. Inspect per-case `.metrics.json` (with `--write-case-metrics`).
3. Confirm no local modifications to scenario generation.

## 9. `make` targets fail

Cause:
- Missing variables for targets requiring inputs (`ingest`, `replay`, `mem2act`, `paper`).

Fix:
1. Provide required variables in command line.
2. Follow usage echo printed by target.

## 10. Parsing failure on custom OpenClaw logs

Cause:
- Non-JSON lines or unexpected schema drift.

Fix:
1. Check `skipped_lines` in manifest.
2. Inspect normalized `raw` blocks for mapping gaps.
3. Extend field mapping heuristics in `normalize.py`.

## 11. Run-to-run mismatch

Cause:
- Inputs changed or run settings differ.

Fix:
1. Compare run manifests and command lines.
2. Re-run determinism checks from `REPRODUCIBILITY.md`.
