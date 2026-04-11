# Reproducibility Protocol

This document defines what is deterministic in the artifact and how to verify it.

## Deterministic Guarantees

1. Synthetic generators produce stable IDs and timestamps.
2. Ingestion uses hash-based event IDs from stable source tuple.
3. Normalized events are stable-sorted before write.
4. Replay metrics are pure computations over input files.
5. No live network/API dependencies are required for core paths.

## Determinism Tests

## Test A: Tier-1 deterministic generation

```bash
python3 generate_tier1.py --out-dir ./runs/det1 --trace-prefix trace_det
python3 generate_tier1.py --out-dir ./runs/det2 --trace-prefix trace_det
shasum -a 256 ./runs/det1/*.events.jsonl ./runs/det2/*.events.jsonl
```

Pass criterion:
- matching hashes for corresponding files.

## Test B: OpenClaw sample deterministic ingestion

```bash
python3 ingest_openclaw.py --openclaw-root ./examples/openclaw_sample --trace-id trace_det_ingest --out-events ./runs/ingest_a.events.jsonl --out-manifest ./runs/ingest_a.manifest.json
python3 ingest_openclaw.py --openclaw-root ./examples/openclaw_sample --trace-id trace_det_ingest --out-events ./runs/ingest_b.events.jsonl --out-manifest ./runs/ingest_b.manifest.json
shasum -a 256 ./runs/ingest_a.events.jsonl ./runs/ingest_b.events.jsonl
```

Pass criterion:
- event JSONL hashes match.

## Test C: Tier-2 sweep repeatability

```bash
python3 run_tier2.py --workloads-dir ./runs/tier2/workloads --out-dir ./runs/tier2_a --budget 180 --policy clawvm --policy oracle_h3
python3 run_tier2.py --workloads-dir ./runs/tier2/workloads --out-dir ./runs/tier2_b --budget 180 --policy clawvm --policy oracle_h3
shasum -a 256 ./runs/tier2_a/tier2.summary.csv ./runs/tier2_b/tier2.summary.csv
```

Pass criterion:
- summary hashes match.

## Non-Deterministic Risk Areas

1. Changing policy knobs in source code.
2. Changing workload definitions.
3. Changing parser heuristics for ingestion.
4. Mixing runs from different code revisions.

## Reproducibility Hygiene

1. Keep command lines in run notes.
2. Keep output manifests in artifact archive.
3. Tag code revision before large sweeps.
4. Do not modify generated files between comparative runs.
5. Separate strict and optimistic baseline reports.

## Recommended Archive Bundle

For each experiment set archive:

1. command log
2. output directory
3. top-level docs version
4. code revision snapshot (or git commit hash when repo is versioned)
