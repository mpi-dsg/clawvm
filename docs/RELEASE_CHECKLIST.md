# Release Checklist

Use this checklist before handing the artifact to a student, collaborator, or reviewer.

## A. Functional Checks

1. `python3 -m py_compile replay_py/clawvm_replay/*.py replay_py/*.py` passes.
2. `run_preliminary_suite.py` completes successfully.
3. Tier-1 report has `all_passed=true`.
4. Tier-2 summary files (`json/csv/md`) are generated.
5. `summarize_for_paper.py` produces `paper.summary.{json,md}`.

## B. Documentation Checks

1. `docs/INDEX.md` links resolve.
2. `EXPERIMENTS.md` commands are executable as written.
3. `replay_py/CLI_REFERENCE.md` matches actual flags.
4. `replay_py/STUDENT_RUNBOOK.md` reflects current workflow.

## C. Reproducibility Checks

1. Tier-1 generation hash check passes.
2. Ingestion hash check passes on sample input.
3. Tier-2 summary reproducibility check passes for fixed inputs.

## D. Baseline Transparency Checks

1. Retrieval baseline semantics documented (`retrieval_only` vs `retrieval_only_cached`).
2. Policy set used in results is recorded in suite manifest.
3. Budget set used in results is recorded in suite manifest.

## E. Handoff Bundle Contents

Provide:

1. Documentation files:
   - `docs/`
   - `EXPERIMENTS.md`
   - `replay_py/CLI_REFERENCE.md`
   - `replay_py/STUDENT_RUNBOOK.md`
2. Output run directory (at least one successful suite run).
3. Command transcript or command list used to generate shared results.

## F. Suggested Minimum Handoff Package

1. `preliminary.report.md`
2. `suite.manifest.json`
3. `tier1/tier1.report.json`
4. `tier2/results/tier2.summary.csv`
5. `tier2/results/paper.summary.md`
