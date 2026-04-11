#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""LRU baseline comparison against ClawVM and Comp-Hybrid.

Runs the LRU policy (pure recency-based upgrade scoring, all other ClawVM
features enabled) across all four synthetic workloads at multiple budgets.

LRU keeps auto-pinning, writeback, and prefetch enabled — only the upgrade
scoring changes from utility-based to pure recency. This isolates the
contribution of ClawVM's utility scoring vs. a simpler eviction heuristic.

Usage:
    python3 lru_baseline.py
    python3 lru_baseline.py --budget 120 180 300
    python3 lru_baseline.py --out-dir runs/lru_custom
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

LRU_POLICY = PolicyConfig(
    name="lru",
    auto_pin_hard=True,
    prefetch_pointer=True,
    writeback_compaction=True,
    writeback_reset=True,
    upgrade_mode="lru",
    pointer_resolves_evidence=True,
    multisession_budget_scale=1.0,
)

COMPARISON_POLICIES = {
    "compaction_hybrid": POLICIES["compaction_hybrid"],
    "lru": LRU_POLICY,
    "clawvm": POLICIES["clawvm"],
}

SCENARIO_NAMES = list(SCENARIOS.keys())

FAULT_KEYS = [
    ("post_compaction_bootstrap_fault", "Boot."),
    ("flush_miss_fault", "Flush"),
    ("duplicate_tool_fault", "DupTool"),
    ("refetch_fault", "Refetch"),
    ("pinned_invariant_miss", "Pinned"),
    ("silent_recall_fault", "Recall"),
]


def run_comparison(budgets: List[int], out_dir: Path) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    total = len(COMPARISON_POLICIES) * len(SCENARIO_NAMES) * len(budgets)
    done = 0

    for budget in budgets:
        for policy_name, policy in COMPARISON_POLICIES.items():
            for scenario_name in SCENARIO_NAMES:
                done += 1
                spec = SCENARIOS[scenario_name](budget)
                print(f"  [{done}/{total}] {policy_name} / {scenario_name} / b={budget} ...",
                      end=" ", flush=True)

                result = run_scenario(spec, policy)

                run_dir = out_dir / policy_name
                run_dir.mkdir(parents=True, exist_ok=True)
                events_path = run_dir / f"{scenario_name}__b{budget}.events.jsonl"
                with events_path.open("w") as fh:
                    for ev in result["trace_events"]:
                        fh.write(json.dumps(ev) + "\n")

                metrics = compute_metrics(result["trace_events"])
                explicit = metrics.get("faults_explicit", {})
                total_explicit = sum(explicit.values())
                thrash = metrics.get("thrash_index", 0.0)

                results.append({
                    "policy": policy_name,
                    "scenario": scenario_name,
                    "budget": budget,
                    "explicit_faults": explicit,
                    "total_explicit": total_explicit,
                    "thrash_index": thrash,
                })
                print(f"faults={total_explicit}, thrash={thrash:.4f}")

    return results


def print_table(results: List[Dict[str, Any]], budgets: List[int]) -> None:
    labels = [lb for _, lb in FAULT_KEYS] + ["Total"]
    header = f"  {'Policy':<20} {'Budget':>6}" + "".join(f"{lb:>8}" for lb in labels) + f"{'Thrash':>8}"
    sep = f"  {'-'*20} {'-'*6}" + "".join(f" {'-'*7}" for _ in labels) + f" {'-'*7}"

    print(f"\n{'='*100}")
    print("  LRU Baseline Comparison")
    print(f"{'='*100}")

    for budget in budgets:
        print(f"\n  Budget = {budget}")
        print(header)
        print(sep)

        for pname in COMPARISON_POLICIES:
            rows = [r for r in results if r["policy"] == pname and r["budget"] == budget]
            if not rows:
                continue
            agg: Dict[str, int] = {}
            total_exp = 0
            total_thrash = 0.0
            for r in rows:
                for key, _ in FAULT_KEYS:
                    agg[key] = agg.get(key, 0) + r["explicit_faults"].get(key, 0)
                total_exp += r["total_explicit"]
                total_thrash += r["thrash_index"]
            avg_thrash = total_thrash / len(rows) if rows else 0

            vals = "".join(f"{agg.get(key, 0):>8}" for key, _ in FAULT_KEYS)
            vals += f"{total_exp:>8}"
            vals += f"{avg_thrash:>8.3f}"
            print(f"  {pname:<20} {budget:>6}{vals}")

    print(f"\n{'='*100}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="LRU baseline comparison")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--budget", type=int, nargs="+", default=[120, 180, 300])
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or Path(f"runs/lru_baseline_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    budgets = args.budget
    total = len(COMPARISON_POLICIES) * len(SCENARIO_NAMES) * len(budgets)

    print(f"LRU baseline: {len(COMPARISON_POLICIES)} policies, "
          f"{len(SCENARIO_NAMES)} scenarios, {len(budgets)} budgets = {total} runs")
    print(f"Output: {out_dir}\n")

    results = run_comparison(budgets, out_dir)

    results_path = out_dir / "lru_baseline_results.json"
    results_path.write_text(json.dumps({
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "budgets": budgets,
        "scenarios": SCENARIO_NAMES,
        "policies": list(COMPARISON_POLICIES.keys()),
        "total_runs": len(results),
        "results": results,
    }, indent=2) + "\n")

    print_table(results, budgets)
    print(f"Results saved to {results_path}")


if __name__ == "__main__":
    main()
