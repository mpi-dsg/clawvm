#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Sensitivity sweep over ClawVM utility scoring weights.

Varies one weight at a time while holding others at their default values,
across all four synthetic workloads at budget=180. Measures explicit faults
and thrash to determine how sensitive the policy is to weight choices.

Default weights (from _calc_upgrade_score / _upgrade_score):
  pin_boost_hard = 2.0
  pin_boost_soft = 0.6
  recency_weight = 0.6
  recompute_weight = 0.4

Sweep ranges chosen to span 0.5x to 2x of each default.

Usage:
    python3 weight_sensitivity.py
    python3 weight_sensitivity.py --budget 180 240
    python3 weight_sensitivity.py --out-dir runs/weight_sweep_custom
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from generate_runtime_traces import SCENARIOS, POLICIES, run_scenario
from clawvm_runtime.selector import PolicyConfig, CLAWVM_POLICY
from clawvm_replay.replay import compute_metrics

SCENARIO_NAMES = list(SCENARIOS.keys())

# Default weight values.
DEFAULTS = {
    "pin_boost_hard": 2.0,
    "pin_boost_soft": 0.6,
    "recency_weight": 0.6,
    "recompute_weight": 0.4,
}

# Sweep ranges per weight.
SWEEPS = {
    "pin_boost_hard": [0.5, 1.0, 1.5, 2.0, 3.0, 4.0],
    "pin_boost_soft": [0.0, 0.3, 0.6, 1.0, 1.5],
    "recency_weight": [0.1, 0.3, 0.6, 0.9, 1.2],
    "recompute_weight": [0.0, 0.2, 0.4, 0.8, 1.2],
}

FAULT_KEYS = [
    ("post_compaction_bootstrap_fault", "Boot."),
    ("flush_miss_fault", "Flush"),
    ("duplicate_tool_fault", "DupTool"),
    ("refetch_fault", "Refetch"),
    ("pinned_invariant_miss", "Pinned"),
    ("silent_recall_fault", "Recall"),
]


def _make_weighted_policy(
    name: str,
    pin_hard: float,
    pin_soft: float,
    recency: float,
    recompute: float,
) -> PolicyConfig:
    """Create a ClawVM policy with custom weights stored as extra attrs."""
    cfg = replace(
        CLAWVM_POLICY,
        name=name,
        upgrade_mode="clawvm_weighted",
    )
    # Attach custom weights as dynamic attributes.
    cfg._pin_boost_hard = pin_hard  # type: ignore[attr-defined]
    cfg._pin_boost_soft = pin_soft  # type: ignore[attr-defined]
    cfg._recency_weight = recency  # type: ignore[attr-defined]
    cfg._recompute_weight = recompute  # type: ignore[attr-defined]
    return cfg


def _patch_upgrade_score():
    """Monkey-patch the runtime _upgrade_score to support clawvm_weighted mode."""
    import clawvm_runtime.selector as sel

    _original = sel._upgrade_score

    def _patched(policy, page, recency, future_count=0):
        if policy.upgrade_mode == "clawvm_weighted":
            from clawvm_runtime.types import PinClass
            pin_hard = getattr(policy, "_pin_boost_hard", 2.0)
            pin_soft = getattr(policy, "_pin_boost_soft", 0.6)
            rec_w = getattr(policy, "_recency_weight", 0.6)
            rc_w = getattr(policy, "_recompute_weight", 0.4)
            pin_boost = pin_hard if page.pin_class == PinClass.HARD else (
                pin_soft if page.pin_class == PinClass.SOFT else 0.0)
            return page.base_utility + pin_boost + (rec_w * recency) + (rc_w * page.recompute_cost)
        return _original(policy, page, recency, future_count)

    sel._upgrade_score = _patched


def run_sweep(budgets: List[int], out_dir: Path) -> List[Dict[str, Any]]:
    _patch_upgrade_score()

    results: List[Dict[str, Any]] = []
    total_runs = sum(len(vals) for vals in SWEEPS.values()) * len(SCENARIO_NAMES) * len(budgets)
    done = 0

    for weight_name, values in SWEEPS.items():
        for val in values:
            weights = dict(DEFAULTS)
            weights[weight_name] = val
            is_default = val == DEFAULTS[weight_name]
            label = f"{weight_name}={val}" + (" (default)" if is_default else "")

            policy = _make_weighted_policy(
                name=label,
                pin_hard=weights["pin_boost_hard"],
                pin_soft=weights["pin_boost_soft"],
                recency=weights["recency_weight"],
                recompute=weights["recompute_weight"],
            )

            for budget in budgets:
                for scenario_name in SCENARIO_NAMES:
                    done += 1
                    spec = SCENARIOS[scenario_name](budget)
                    print(f"  [{done}/{total_runs}] {label} / {scenario_name} / b={budget} ...",
                          end=" ", flush=True)

                    result = run_scenario(spec, policy)

                    run_dir = out_dir / weight_name
                    run_dir.mkdir(parents=True, exist_ok=True)
                    safe = label.replace(" ", "_").replace("=", "_").replace("(", "").replace(")", "")
                    events_path = run_dir / f"{safe}__{scenario_name}__b{budget}.events.jsonl"
                    with events_path.open("w") as fh:
                        for ev in result["trace_events"]:
                            fh.write(json.dumps(ev) + "\n")

                    metrics = compute_metrics(result["trace_events"])
                    explicit = metrics.get("faults_explicit", {})
                    total_explicit = sum(explicit.values())
                    thrash = metrics.get("thrash_index", 0.0)

                    results.append({
                        "weight": weight_name,
                        "value": val,
                        "is_default": is_default,
                        "label": label,
                        "scenario": scenario_name,
                        "budget": budget,
                        "explicit_faults": explicit,
                        "total_explicit": total_explicit,
                        "thrash_index": thrash,
                    })
                    print(f"faults={total_explicit}, thrash={thrash:.4f}")

    return results


def print_table(results: List[Dict[str, Any]], budgets: List[int]) -> None:
    print(f"\n{'='*100}")
    print("  ClawVM Utility Weight Sensitivity Sweep")
    print(f"{'='*100}")

    for weight_name in SWEEPS:
        weight_results = [r for r in results if r["weight"] == weight_name]
        if not weight_results:
            continue

        for budget in budgets:
            print(f"\n  --- {weight_name} (budget={budget}) ---")
            header = f"  {'Value':>8}  {'Default':>7}  {'Total Faults':>12}  {'Thrash':>8}  {'Boot.':>6}  {'Flush':>6}  {'Dup+Ref':>8}"
            sep = f"  {'-'*8}  {'-'*7}  {'-'*12}  {'-'*8}  {'-'*6}  {'-'*6}  {'-'*8}"
            print(header)
            print(sep)

            seen_values = []
            for r in weight_results:
                if r["value"] not in seen_values:
                    seen_values.append(r["value"])

            for val in seen_values:
                rows = [r for r in weight_results
                        if r["value"] == val and r["budget"] == budget]
                if not rows:
                    continue
                total_f = sum(r["total_explicit"] for r in rows)
                avg_thrash = sum(r["thrash_index"] for r in rows) / len(rows)
                boot = sum(r["explicit_faults"].get("post_compaction_bootstrap_fault", 0) for r in rows)
                flush = sum(r["explicit_faults"].get("flush_miss_fault", 0) for r in rows)
                dup_ref = sum(
                    r["explicit_faults"].get("duplicate_tool_fault", 0)
                    + r["explicit_faults"].get("refetch_fault", 0)
                    for r in rows
                )
                is_def = rows[0]["is_default"]
                marker = "  *" if is_def else ""
                print(f"  {val:>8.1f}  {'yes' if is_def else '':>7}  {total_f:>12}  {avg_thrash:>8.4f}  {boot:>6}  {flush:>6}  {dup_ref:>8}{marker}")

    print(f"\n  * = default weight value")
    print(f"{'='*100}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="ClawVM utility weight sensitivity sweep")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--budget", type=int, nargs="+", default=[180])
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or Path(f"runs/weight_sweep_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    budgets = args.budget
    total_variants = sum(len(v) for v in SWEEPS.values())
    total_runs = total_variants * len(SCENARIO_NAMES) * len(budgets)

    print(f"Weight sensitivity sweep: {total_variants} variants, "
          f"{len(SCENARIO_NAMES)} scenarios, {len(budgets)} budgets = {total_runs} runs")
    print(f"Output: {out_dir}\n")

    results = run_sweep(budgets, out_dir)

    results_path = out_dir / "weight_sensitivity_results.json"
    results_path.write_text(json.dumps({
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "budgets": budgets,
        "scenarios": SCENARIO_NAMES,
        "defaults": DEFAULTS,
        "sweeps": {k: list(v) for k, v in SWEEPS.items()},
        "total_runs": len(results),
        "results": results,
    }, indent=2) + "\n")

    print_table(results, budgets)
    print(f"Results saved to {results_path}")


if __name__ == "__main__":
    main()
