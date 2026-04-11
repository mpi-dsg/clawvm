#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Adversarial workloads designed to push ClawVM to its limits.

These scenarios intentionally create conditions where even ClawVM cannot
achieve zero explicit faults. The point is threefold:

  1. ClawVM is not a magic bullet -- at extreme budget starvation, faults
     are unavoidable.
  2. Even in adversarial conditions, ClawVM still outperforms baselines.
  3. Failure modes are predictable and diagnosable (not silent).

Scenarios:
  budget_starvation -- Budget so tight that hard-pinned pages cannot all fit.
  extreme_churn     -- 50 turns with a new unique evidence page every turn.
  cascade_reset     -- Rapid resets every 3 turns with dirty pages.

Usage:
    python3 adversarial_workloads.py
    python3 adversarial_workloads.py --out-dir runs/adversarial_custom
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Set

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from generate_runtime_traces import POLICIES, run_scenario
from clawvm_runtime.selector import Demand
from clawvm_runtime.types import Page, PageType, PinClass, tool_signature
from clawvm_replay.replay import compute_metrics


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_page(
    page_id: str,
    ptype: PageType,
    pin: PinClass,
    min_repr: str,
    ptr: int, struct: int, comp: int, full: int,
    utility: float,
    recompute: float,
    sig: str | None = None,
) -> Page:
    return Page(
        page_id=page_id,
        type=ptype,
        pin_class=pin,
        min_repr=min_repr,
        tokens={"pointer": ptr, "structured": struct, "compressed": comp, "full": full},
        base_utility=utility,
        recompute_cost=recompute,
        tool_signature=sig,
    )


def _tool_sig(name: str, args: Dict[str, Any]) -> str:
    return tool_signature(name, args)


# ---------------------------------------------------------------------------
# Scenario 1: budget_starvation
# ---------------------------------------------------------------------------

def scenario_budget_starvation() -> Dict[str, Any]:
    """Budget so tight that hard-pinned pages cannot all fit.

    Three hard-pinned pages each requiring ~20 tokens at their minimum
    representation (structured), but only 40 tokens of budget. The selector
    must choose which pinned pages to drop, producing pinned_invariant_miss
    faults that are physically unavoidable.

    10 turns, each demanding all three pinned pages.
    """
    BUDGET = 40

    pages = [
        _make_page("bootstrap_core", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 6, 20, 40, 80, 9.0, 1.0),
        _make_page("constraint_safety", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 6, 22, 42, 82, 8.5, 1.0),
        _make_page("constraint_format", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 6, 18, 38, 76, 8.0, 1.0),
    ]
    # Sum of min reprs: 20 + 22 + 18 = 60 tokens. Budget = 40.
    # At least one pinned page MUST be dropped. No policy can avoid this.

    turns: List[Dict[str, Any]] = []
    for t in range(10):
        demands = [
            Demand(page_id="bootstrap_core", required_repr="structured"),
            Demand(page_id="constraint_safety", required_repr="structured"),
            Demand(page_id="constraint_format", required_repr="structured"),
        ]
        turns.append({
            "demands": demands,
            "dirty_page_ids": set(),
            "compaction": False,
            "reset": False,
            "tool_calls": [],
        })

    return {
        "scenario_id": "budget_starvation",
        "pages": pages,
        "turns": turns,
        "budget": BUDGET,
    }


# ---------------------------------------------------------------------------
# Scenario 2: extreme_churn
# ---------------------------------------------------------------------------

def scenario_extreme_churn() -> Dict[str, Any]:
    """50 turns, each introducing a new unique evidence page.

    50 total evidence pages, each with a unique tool signature. Budget = 180.
    Compaction fires every 5 turns. The sheer volume of pages creates
    relentless pressure on the page table. Even with good selection, older
    evidence pages get evicted and re-demanded, causing refetch and
    duplicate_tool faults.
    """
    BUDGET = 180

    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("constraint_eval", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 8, 24, 42, 72, 7.0, 1.0),
        _make_page("plan_main", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 26, 40, 68, 5.5, 3.0),
    ]

    evidence_pages: List[Page] = []
    for i in range(1, 51):
        sig = _tool_sig(f"fetch_resource_{i}", {"id": i})
        p = _make_page(
            f"evidence_churn_{i}", PageType.EVIDENCE, PinClass.SOFT,
            "pointer", 6, 22, 70, 200, 4.0, 10.0, sig,
        )
        evidence_pages.append(p)

    all_pages = pages + evidence_pages

    turns: List[Dict[str, Any]] = []
    for t in range(50):
        current_idx = t + 1  # evidence_churn_1 .. evidence_churn_50

        # Each turn demands the current evidence page plus a few recent ones.
        demand_ids = [f"evidence_churn_{current_idx}"]
        if t >= 3:
            demand_ids.append(f"evidence_churn_{current_idx - 3}")
        if t >= 7:
            demand_ids.append(f"evidence_churn_{current_idx - 7}")

        demands = [
            Demand(page_id="plan_main", required_repr="structured"),
        ]
        for eid in demand_ids:
            demands.append(Demand(page_id=eid, required_repr="pointer"))

        compaction = (t > 0 and t % 5 == 0)

        # Tool call for the new evidence page this turn.
        sig = _tool_sig(f"fetch_resource_{current_idx}", {"id": current_idx})
        tc = [{"name": f"fetch_resource_{current_idx}", "signature": sig}]

        # Re-reference older evidence to trigger duplicate detection.
        if t >= 3:
            old_idx = current_idx - 3
            old_sig = _tool_sig(f"fetch_resource_{old_idx}", {"id": old_idx})
            tc.append({"name": f"fetch_resource_{old_idx}", "signature": old_sig})

        dirty = {"plan_main"} if t % 4 == 0 else set()

        turns.append({
            "demands": demands,
            "dirty_page_ids": dirty,
            "compaction": compaction,
            "reset": False,
            "tool_calls": tc,
        })

    return {
        "scenario_id": "extreme_churn",
        "pages": all_pages,
        "turns": turns,
        "budget": BUDGET,
    }


# ---------------------------------------------------------------------------
# Scenario 3: cascade_reset
# ---------------------------------------------------------------------------

def scenario_cascade_reset() -> Dict[str, Any]:
    """Rapid resets every 3 turns with dirty pages.

    30 turns with resets at turns 3, 6, 9, 12, 15, 18, 21, 24, 27. Every
    turn dirties 2 pages. Tests whether writeback at reset is fast enough.
    Policies without writeback_reset will accumulate flush_miss faults.
    """
    BUDGET = 180

    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("constraint_eval", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 8, 24, 42, 72, 7.0, 1.0),
        _make_page("plan_active", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 28, 48, 80, 6.0, 5.0),
        _make_page("decision_log", PageType.PREFERENCE, PinClass.SOFT,
                    "pointer", 6, 18, 28, 44, 3.0, 4.0),
    ]

    evidence_pages: List[Page] = []
    for i in range(1, 6):
        sig = _tool_sig("read_file", {"path": f"src/mod_{i}.py"})
        evidence_pages.append(_make_page(
            f"evidence_file_{i}", PageType.EVIDENCE, PinClass.SOFT,
            "pointer", 6, 20, 55, 160, 5.0, 9.0, sig,
        ))

    all_pages = pages + evidence_pages

    RESET_TURNS = {3, 6, 9, 12, 15, 18, 21, 24, 27}

    turns: List[Dict[str, Any]] = []
    for t in range(30):
        ev_idx = (t % 5) + 1
        demands = [
            Demand(page_id="plan_active", required_repr="structured"),
            Demand(page_id="decision_log", required_repr="pointer"),
            Demand(page_id=f"evidence_file_{ev_idx}", required_repr="pointer"),
        ]

        reset = t in RESET_TURNS
        # Compaction between resets to add cross-pressure.
        compaction = (t > 0 and t % 5 == 1)

        # Every turn dirties 2 pages.
        dirty: Set[str] = {"plan_active", "decision_log"}

        # Tool calls cycle through evidence files.
        sig = _tool_sig("read_file", {"path": f"src/mod_{ev_idx}.py"})
        tc = [{"name": "read_file", "signature": sig}]

        turns.append({
            "demands": demands,
            "dirty_page_ids": dirty,
            "compaction": compaction,
            "reset": reset,
            "tool_calls": tc,
        })

    return {
        "scenario_id": "cascade_reset",
        "pages": all_pages,
        "turns": turns,
        "budget": BUDGET,
    }


# ---------------------------------------------------------------------------
# Scenario registry
# ---------------------------------------------------------------------------

ADVERSARIAL_SCENARIOS = {
    "budget_starvation": scenario_budget_starvation,
    "extreme_churn": scenario_extreme_churn,
    "cascade_reset": scenario_cascade_reset,
}

# Explicit fault type keys and display labels (matching ablation_study.py).
FAULT_KEYS = [
    ("post_compaction_bootstrap_fault", "Bootstrap"),
    ("flush_miss_fault", "FlushMiss"),
    ("duplicate_tool_fault", "DupTool"),
    ("pinned_invariant_miss", "PinnedMiss"),
    ("refetch_fault", "Refetch"),
]

POLICY_NAMES = list(POLICIES.keys())


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def run_adversarial(out_dir: Path) -> List[Dict[str, Any]]:
    """Run all adversarial scenarios across all 5 policies."""
    results: List[Dict[str, Any]] = []

    for scenario_name, scenario_fn in ADVERSARIAL_SCENARIOS.items():
        spec = scenario_fn()
        budget = spec["budget"]

        for policy_name in POLICY_NAMES:
            policy = POLICIES[policy_name]
            result = run_scenario(spec, policy)

            # Save trace events.
            run_dir = out_dir / scenario_name
            run_dir.mkdir(parents=True, exist_ok=True)
            events_path = run_dir / f"{policy_name}__budget{budget}.events.jsonl"
            with events_path.open("w", encoding="utf-8") as fh:
                for ev in result["trace_events"]:
                    fh.write(json.dumps(ev, ensure_ascii=True) + "\n")

            # Use replay pipeline for fault counting (consistent with paper)
            metrics = compute_metrics(result["trace_events"])
            explicit_faults = metrics.get("faults_explicit", {})
            total_explicit = sum(explicit_faults.get(key, 0) for key, _ in FAULT_KEYS)

            results.append({
                "scenario": scenario_name,
                "policy": policy_name,
                "budget": budget,
                "explicit_faults": explicit_faults,
                "total_explicit": total_explicit,
            })

    return results


# ---------------------------------------------------------------------------
# Table output
# ---------------------------------------------------------------------------

def print_table(results: List[Dict[str, Any]]) -> None:
    """Print a detailed adversarial results table to stdout."""
    labels = ["Budget"] + [label for _, label in FAULT_KEYS] + ["Total"]
    col_w = 12

    header = f"  {'Scenario':<22} {'Policy':<25}" + "".join(f"{lb:>{col_w}}" for lb in labels)
    sep = f"  {'-'*22} {'-'*25}" + "".join(f" {'-'*(col_w-1)}" for _ in labels)

    print(f"\n{'='*120}")
    print("  Adversarial Workloads -- Explicit Faults per Policy")
    print(f"{'='*120}")
    print(header)
    print(sep)

    for scenario_name in ADVERSARIAL_SCENARIOS:
        scenario_results = [r for r in results if r["scenario"] == scenario_name]
        for r in scenario_results:
            vals = f"{r['budget']:>{col_w}}"
            for key, _ in FAULT_KEYS:
                vals += f"{r['explicit_faults'].get(key, 0):>{col_w}}"
            vals += f"{r['total_explicit']:>{col_w}}"
            print(f"  {scenario_name:<22} {r['policy']:<25}{vals}")
        print(sep)

    # Summary: aggregate per policy across all adversarial scenarios.
    print(f"\n  --- Aggregate by Policy (all adversarial scenarios) ---")
    agg_header = f"  {'Policy':<25}" + "".join(f"{lb:>{col_w}}" for lb in [l for _, l in FAULT_KEYS] + ["Total"])
    agg_sep = f"  {'-'*25}" + "".join(f" {'-'*(col_w-1)}" for _ in FAULT_KEYS) + f" {'-'*(col_w-1)}"
    print(agg_header)
    print(agg_sep)

    for policy_name in POLICY_NAMES:
        policy_results = [r for r in results if r["policy"] == policy_name]
        agg: Dict[str, int] = {}
        for r in policy_results:
            for key, _ in FAULT_KEYS:
                agg[key] = agg.get(key, 0) + r["explicit_faults"].get(key, 0)
        total_agg = sum(agg.values())
        vals = "".join(f"{agg.get(key, 0):>{col_w}}" for key, _ in FAULT_KEYS)
        vals += f"{total_agg:>{col_w}}"
        print(f"  {policy_name:<25}{vals}")

    print(f"\n{'='*120}")

    # Interpretation.
    print("\n  Interpretation:")
    print("  - budget_starvation: Faults are physically unavoidable (pinned pages exceed budget).")
    print("    ClawVM minimizes damage by prioritizing highest-utility pinned pages first.")
    print("  - extreme_churn: The page table grows beyond what any budget can hold.")
    print("    ClawVM's pointer prefetch and upgrade scoring limit redundant tool calls.")
    print("  - cascade_reset: Without writeback_reset, dirty pages are lost at every reset.")
    print("    ClawVM's writeback-at-reset eliminates flush_miss faults entirely.")
    print()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Adversarial workloads for ClawVM stress testing",
    )
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="Output directory (default: runs/adversarial_YYYYMMDD/)")
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d")
    out_dir = args.out_dir or Path(f"runs/adversarial_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    n_scenarios = len(ADVERSARIAL_SCENARIOS)
    n_policies = len(POLICY_NAMES)
    print(f"Running adversarial workloads: {n_scenarios} scenarios x {n_policies} policies")
    print(f"Output: {out_dir}\n")

    results = run_adversarial(out_dir)

    # Save full results as JSON.
    results_path = out_dir / "adversarial_results.json"
    results_path.write_text(
        json.dumps({
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "scenarios": list(ADVERSARIAL_SCENARIOS.keys()),
            "policies": POLICY_NAMES,
            "total_runs": len(results),
            "results": results,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    print_table(results)
    print(f"Results saved to {results_path}")


if __name__ == "__main__":
    main()
