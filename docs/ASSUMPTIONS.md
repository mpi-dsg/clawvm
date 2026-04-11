# Assumptions and Modeling Choices

This document records explicit assumptions to prevent hidden evaluation bias.

## 1. Artifact Scope

1. Replay-first evaluation artifact, not a live production gateway.
2. Deterministic synthetic and replay analysis prioritized over model-output realism.

## 2. Pointer Semantics for Evidence

1. `retrieval_only` assumes pointers do not resolve payload.
2. `retrieval_only_cached` assumes pointers resolve payload.
3. `compaction_hybrid`, `clawvm`, `oracle_h3` assume pointer-resolvable evidence.

Rationale:

- The two retrieval-only variants define strict and optimistic bounds.

## 3. Oracle Approximation

1. `oracle_h3` uses bounded horizon 3 for future-aware upgrades.
2. It is an approximation, not a global optimum proof.

## 4. Workload Intent

1. Tier-1 intentionally injects failures to validate detection/gating.
2. Tier-2 intentionally stresses residency and lifecycle pressure.
3. Tier-2 does not claim to be a direct trace of production traffic.

## 5. Metrics as Control-Plane Signals

1. Metrics reflect memory-management behavior, not intrinsic model quality.
2. `quality_proxy` in Tier-2 is a simulator-side convenience score.

## 6. Determinism Boundaries

Determinism is guaranteed for:

1. Synthetic generation.
2. Replay calculations.
3. Fixed input ingestion mappings.

Determinism can break if:

1. Input files change.
2. Heuristic extraction code changes.
3. Policy/workload definitions change.

## 7. Paper Reporting Rule

Whenever reporting comparisons, include:

1. policy list
2. budget list
3. workload list
4. pointer semantics baseline note
5. oracle horizon note
