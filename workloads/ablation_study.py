#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ablation study over ClawVM runtime engine.

Two complementary ablation modes:
  1. Additive: start from the bare retrieval_only baseline and add one feature
     at a time, showing each feature's marginal contribution.
  2. Subtractive: start from full ClawVM and remove one feature at a time,
     showing redundancy/compensation between features.

Runs all four scenarios at multiple budgets (tight + mid-range) where feature
differences are most visible.

Usage:
    python3 ablation_study.py
    python3 ablation_study.py --budget 120 180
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

# ---------------------------------------------------------------------------
# Baseline: retrieval_only (everything off)
# ---------------------------------------------------------------------------

BASELINE = PolicyConfig(
    name="baseline",
    auto_pin_hard=False,
    prefetch_pointer=False,
    writeback_compaction=False,
    writeback_reset=False,
    upgrade_mode="none",
    pointer_resolves_evidence=False,
    multisession_budget_scale=0.78,
)

# ---------------------------------------------------------------------------
# Additive ablation: add ONE feature to the baseline
# ---------------------------------------------------------------------------

ADDITIVE_VARIANTS: Dict[str, PolicyConfig] = {
    "baseline": BASELINE,
    "+pin": replace(BASELINE, name="+pin", auto_pin_hard=True),
    "+resolve": replace(BASELINE, name="+resolve", pointer_resolves_evidence=True),
    "+wb_compact": replace(BASELINE, name="+wb_compact", writeback_compaction=True),
    "+wb_reset": replace(BASELINE, name="+wb_reset", writeback_reset=True),
    "+upgrade": replace(BASELINE, name="+upgrade", upgrade_mode="recency"),
    "+prefetch": replace(BASELINE, name="+prefetch", prefetch_pointer=True),
    "full (clawvm)": CLAWVM_POLICY,
}

# ---------------------------------------------------------------------------
# Subtractive ablation: remove ONE feature from full ClawVM
# ---------------------------------------------------------------------------

SUBTRACTIVE_VARIANTS: Dict[str, PolicyConfig] = {
    "full (clawvm)": CLAWVM_POLICY,
    "-pin": replace(CLAWVM_POLICY, name="-pin", auto_pin_hard=False),
    "-resolve": replace(CLAWVM_POLICY, name="-resolve", pointer_resolves_evidence=False),
    "-wb_compact": replace(CLAWVM_POLICY, name="-wb_compact", writeback_compaction=False),
    "-wb_reset": replace(CLAWVM_POLICY, name="-wb_reset", writeback_reset=False),
    "-upgrade": replace(CLAWVM_POLICY, name="-upgrade", upgrade_mode="none"),
    "-prefetch": replace(CLAWVM_POLICY, name="-prefetch", prefetch_pointer=False),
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


def run_variants(
    variants: Dict[str, PolicyConfig],
    budgets: List[int],
    out_dir: Path,
    prefix: str,
) -> List[Dict[str, Any]]:
    """Run all variants across all scenarios and budgets."""
    results: List[Dict[str, Any]] = []

    for budget in budgets:
        for variant_name, policy in variants.items():
            for scenario_name in SCENARIO_NAMES:
                spec = SCENARIOS[scenario_name](budget)
                result = run_scenario(spec, policy)

                # Save trace events
                run_dir = out_dir / prefix / scenario_name
                run_dir.mkdir(parents=True, exist_ok=True)
                safe_name = variant_name.replace(" ", "_").replace("(", "").replace(")", "")
                events_path = run_dir / f"{safe_name}__b{budget}.events.jsonl"
                with events_path.open("w") as fh:
                    for ev in result["trace_events"]:
                        fh.write(json.dumps(ev) + "\n")

                # Use replay pipeline for fault counting (same as paper numbers)
                metrics = compute_metrics(result["trace_events"])
                explicit = metrics.get("faults_explicit", {})
                total_explicit = sum(explicit.values())

                results.append({
                    "variant": variant_name,
                    "scenario": scenario_name,
                    "budget": budget,
                    "explicit_faults": explicit,
                    "total_explicit": total_explicit,
                    "total_faults": metrics.get("total_faults", 0),
                    "thrash_index": metrics.get("thrash_index", 0),
                })

    return results


def print_table(
    results: List[Dict[str, Any]],
    variants: Dict[str, PolicyConfig],
    budgets: List[int],
    title: str,
) -> None:
    """Print compact ablation table."""
    labels = [lb for _, lb in FAULT_KEYS] + ["Total"]
    header = f"  {'Variant':<16} {'Budget':>6}" + "".join(f"{lb:>8}" for lb in labels) + f"{'Thrash':>8}"
    sep = f"  {'-'*16} {'-'*6}" + "".join(f" {'-'*7}" for _ in labels) + f" {'-'*7}"

    print(f"\n{'='*100}")
    print(f"  {title}")
    print(f"{'='*100}")

    for budget in budgets:
        print(f"\n  Budget = {budget}")
        print(header)
        print(sep)

        for vn in variants:
            rows = [r for r in results if r["variant"] == vn and r["budget"] == budget]
            if not rows:
                continue
            # Aggregate across scenarios
            agg_explicit: Dict[str, int] = {}
            total_exp = 0
            total_thrash = 0.0
            for r in rows:
                for key, _ in FAULT_KEYS:
                    agg_explicit[key] = agg_explicit.get(key, 0) + r["explicit_faults"].get(key, 0)
                total_exp += r["total_explicit"]
                total_thrash += r["thrash_index"]
            avg_thrash = total_thrash / len(rows) if rows else 0

            vals = "".join(f"{agg_explicit.get(key, 0):>8}" for key, _ in FAULT_KEYS)
            vals += f"{total_exp:>8}"
            vals += f"{avg_thrash:>8.3f}"
            print(f"  {vn:<16} {budget:>6}{vals}")

    print(f"\n{'='*100}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="ClawVM ablation study")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--budget", type=int, nargs="+", default=[120, 180])
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d")
    out_dir = args.out_dir or Path(f"runs/ablation_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    budgets = args.budget

    print(f"Ablation study: additive ({len(ADDITIVE_VARIANTS)} variants) + "
          f"subtractive ({len(SUBTRACTIVE_VARIANTS)} variants)")
    print(f"Scenarios: {len(SCENARIO_NAMES)}, Budgets: {budgets}")
    print(f"Output: {out_dir}\n")

    # Run additive ablation
    add_results = run_variants(ADDITIVE_VARIANTS, budgets, out_dir, "additive")
    print_table(add_results, ADDITIVE_VARIANTS, budgets,
                "Additive Ablation — Feature Added to Bare Baseline")

    # Run subtractive ablation
    sub_results = run_variants(SUBTRACTIVE_VARIANTS, budgets, out_dir, "subtractive")
    print_table(sub_results, SUBTRACTIVE_VARIANTS, budgets,
                "Subtractive Ablation — Feature Removed from Full ClawVM")

    # Save results
    all_data = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "budgets": budgets,
        "scenarios": SCENARIO_NAMES,
        "additive": {
            "variants": list(ADDITIVE_VARIANTS.keys()),
            "results": add_results,
        },
        "subtractive": {
            "variants": list(SUBTRACTIVE_VARIANTS.keys()),
            "results": sub_results,
        },
    }
    results_path = out_dir / "ablation_results.json"
    results_path.write_text(json.dumps(all_data, indent=2) + "\n")
    print(f"Results saved to {results_path}")


if __name__ == "__main__":
    main()
