# Tier-2 Paper Summary

Target policy: `clawvm`
Baselines: `compaction_hybrid`, `retrieval_only`, `retrieval_only_cached`

## policy_controllable_faults

| Baseline | Baseline Avg | Target Avg | Reduction (%) |
|---|---:|---:|---:|
| compaction_hybrid | 2.708333 | 0.000000 | 100.00 |
| retrieval_only | 68.250000 | 0.000000 | 100.00 |
| retrieval_only_cached | 11.250000 | 0.000000 | 100.00 |

## total_faults

| Baseline | Baseline Avg | Target Avg | Reduction (%) |
|---|---:|---:|---:|
| compaction_hybrid | 3.208333 | 0.500000 | 84.42 |
| retrieval_only | 68.750000 | 0.500000 | 99.27 |
| retrieval_only_cached | 11.750000 | 0.500000 | 95.74 |

## fault_duplicate_tool

| Baseline | Baseline Avg | Target Avg | Reduction (%) |
|---|---:|---:|---:|
| compaction_hybrid | 0.000000 | 0.000000 | 0.00 |
| retrieval_only | 27.000000 | 0.000000 | 100.00 |
| retrieval_only_cached | 0.000000 | 0.000000 | 0.00 |

## fault_flush_miss

| Baseline | Baseline Avg | Target Avg | Reduction (%) |
|---|---:|---:|---:|
| compaction_hybrid | 1.250000 | 0.000000 | 100.00 |
| retrieval_only | 6.250000 | 0.000000 | 100.00 |
| retrieval_only_cached | 6.250000 | 0.000000 | 100.00 |

## thrash_index

| Baseline | Baseline Avg | Target Avg | Reduction (%) |
|---|---:|---:|---:|
| compaction_hybrid | 0.054584 | 0.010204 | 81.31 |
| retrieval_only | 2.194651 | 0.010204 | 99.54 |
| retrieval_only_cached | 0.203992 | 0.010204 | 95.00 |

