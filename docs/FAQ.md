# FAQ

## 1. Do we need real OpenClaw traces to use the artifact?

No for implementation and preliminary evaluation.
Yes for external realism claims tied to deployed traces.

## 2. Why are there two retrieval-only baselines?

They represent two evidence-pointer assumptions:

- strict pointer-only metadata (`retrieval_only`)
- pointer resolves payload via cache (`retrieval_only_cached`)

Both should be reported for sensitivity.

## 3. Why does `oracle_h3` sometimes match `clawvm`?

In some workloads/budgets the online policy is already close to local optimum under horizon-3 approximation.

## 4. Is Tier-1 an optimization benchmark?

No.
Tier-1 is correctness gating.
It should pass before optimization sweeps.

## 5. Is Tier-2 intended to mimic exact production traffic?

No.
It is controlled stress designed for causal comparison under deterministic conditions.

## 6. Where should paper numbers come from first?

Start with Tier-2 summary CSV and paper summary tables.
Then add real trace replay once available.

## 7. Can we run this without internet?

Yes for all current core paths.
Only external benchmark downloads (if any) require internet.

## 8. How do we add a new policy?

1. Add policy map entry in `tier2.py`.
2. Run Tier-2 sweeps with/without new policy.
3. Document semantics in `docs/POLICIES.md`.

## 9. How do we add a new workload?

1. Add scenario builder in `tier2.py`.
2. Register in `generate_tier2_workloads`.
3. Regenerate and rerun sweeps.
4. Document stress intent in `docs/WORKLOADS.md`.

## 10. What is the minimum output bundle to share with another student?

1. Output run directory.
2. Command log.
3. `EXPERIMENTS.md` and docs index.
4. Any benchmark input files used.
