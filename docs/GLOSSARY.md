# Glossary

## DecisionTrace

Normalized event format used for replay and analysis.

## Tier-1

Deterministic lifecycle regression scenarios with assertions.

## Tier-2

Deterministic synthetic workload family for policy/budget comparison.

## Page Representation

Fidelity level for a page:
- `none`
- `pointer`
- `structured`
- `compressed`
- `full`

## Pinned Invariant

Page requirement that must not be dropped below minimum representation.

## Flush Miss Fault

Lifecycle boundary hit while dirty state lacks validated commit.

## Silent Recall Fault

Recall returns empty while deny/error reason exists.

## Refetch Fault

Evidence must be fetched again due to insufficient residency.

## Duplicate Tool Fault

Equivalent tool call repeated due to missing/resolution failure.

## Oracle Gap

Difference between online policy fault level and bounded oracle fault level.

## Thrash Index

Fault pressure proxy:
- higher means less stable residency behavior.

## Strict Retrieval Baseline

`retrieval_only`, where pointer metadata does not resolve evidence payload.

## Cached Retrieval Baseline

`retrieval_only_cached`, where pointer metadata resolves evidence payload.
