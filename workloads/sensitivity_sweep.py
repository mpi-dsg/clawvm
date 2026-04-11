#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Sensitivity sweep over evidence_heavy scenario parameters.

Varies one parameter at a time while holding others at default, comparing
ClawVM vs compaction_hybrid at budget=180. This demonstrates results are
robust across parameter choices and not cherry-picked.

Sweep dimensions:
  1. Page count:          4, 6 (default), 8, 10 evidence pages
  2. Compaction frequency: every 2, 4 (default), 6, 8 turns
  3. Evidence token size:  small, default, large

Usage:
    python3 sensitivity_sweep.py
    python3 sensitivity_sweep.py --out-dir runs/sweep_custom
    python3 sensitivity_sweep.py --budget 240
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

from generate_runtime_traces import POLICIES, run_scenario, _make_page, _tool_sig
from clawvm_runtime.selector import Demand
from clawvm_runtime.types import PageType, PinClass


# ---------------------------------------------------------------------------
# Default evidence_heavy parameters
# ---------------------------------------------------------------------------

DEFAULT_PAGE_COUNT = 6
DEFAULT_COMPACTION_FREQ = 4
DEFAULT_EVIDENCE_TOKENS = {"pointer": 6, "structured": 20, "compressed": 70, "full": 200}

EVIDENCE_TOKEN_PRESETS = {
    "small":   {"pointer": 4,  "structured": 14,  "compressed": 50,  "full": 140},
    "default": {"pointer": 6,  "structured": 20,  "compressed": 70,  "full": 200},
    "large":   {"pointer": 8,  "structured": 30,  "compressed": 100, "full": 300},
}

SWEEP_POLICIES = ["clawvm", "compaction_hybrid"]
NUM_TURNS = 30


# ---------------------------------------------------------------------------
# Parameterized scenario builder
# ---------------------------------------------------------------------------

def build_evidence_heavy(
    budget: int,
    *,
    page_count: int = DEFAULT_PAGE_COUNT,
    compaction_freq: int = DEFAULT_COMPACTION_FREQ,
    evidence_tokens: Dict[str, int] | None = None,
    scenario_id: str = "evidence_heavy",
) -> Dict[str, Any]:
    """Build an evidence_heavy scenario with configurable parameters.

    Args:
        budget: Token budget.
        page_count: Number of evidence pages (1..page_count).
        compaction_freq: Compaction fires every N turns.
        evidence_tokens: Token sizes for evidence pages.
        scenario_id: Label for this configuration.
    """
    if evidence_tokens is None:
        evidence_tokens = DEFAULT_EVIDENCE_TOKENS

    # Fixed infrastructure pages.
    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("constraint_eval", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 8, 24, 42, 72, 7.0, 1.0),
        _make_page("plan_main", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 26, 40, 68, 5.5, 3.0),
    ]

    # Evidence pages with configurable count and token sizes.
    for i in range(1, page_count + 1):
        sig = _tool_sig("fetch_doc", {"doc": i})
        p = _make_page(
            f"evidence_{i}", PageType.EVIDENCE, PinClass.SOFT,
            "pointer",
            evidence_tokens["pointer"],
            evidence_tokens["structured"],
            evidence_tokens["compressed"],
            evidence_tokens["full"],
            5.0, 10.0, sig,
        )
        pages.append(p)

    # Build compaction turn set.
    compaction_turns: Set[int] = set()
    t = compaction_freq
    while t < NUM_TURNS:
        compaction_turns.add(t)
        t += compaction_freq

    # Build turn sequence.
    turns = []
    for t in range(NUM_TURNS):
        a = (t % page_count) + 1
        b = ((t + 2) % page_count) + 1
        demands = [
            Demand(page_id="plan_main", required_repr="structured"),
            Demand(page_id=f"evidence_{a}", required_repr="pointer"),
            Demand(page_id=f"evidence_{b}", required_repr="pointer"),
        ]
        dirty = {"plan_main"} if (t % 3 == 0) else set()
        compaction = t in compaction_turns

        sig_a = _tool_sig("fetch_doc", {"doc": a})
        sig_b = _tool_sig("fetch_doc", {"doc": b})
        tc = [
            {"name": "fetch_doc", "signature": sig_a},
            {"name": "fetch_doc", "signature": sig_b},
        ]

        turns.append({
            "demands": demands,
            "dirty_page_ids": dirty,
            "compaction": compaction,
            "reset": False,
            "tool_calls": tc,
        })

    return {
        "scenario_id": scenario_id,
        "pages": pages,
        "turns": turns,
        "budget": budget,
    }


# ---------------------------------------------------------------------------
# Sweep configurations
# ---------------------------------------------------------------------------

def sweep_page_count(budget: int) -> List[Dict[str, Any]]:
    """Vary evidence page count: 4, 6, 8, 10."""
    configs = []
    for n in [4, 6, 8, 10]:
        label = f"pages={n}" + (" (default)" if n == DEFAULT_PAGE_COUNT else "")
        configs.append({
            "dimension": "page_count",
            "value": n,
            "label": label,
            "spec": build_evidence_heavy(
                budget, page_count=n,
                scenario_id=f"evidence_heavy__pages_{n}",
            ),
        })
    return configs


def sweep_compaction_freq(budget: int) -> List[Dict[str, Any]]:
    """Vary compaction frequency: every 2, 4, 6, 8 turns."""
    configs = []
    for freq in [2, 4, 6, 8]:
        label = f"compact_every={freq}" + (" (default)" if freq == DEFAULT_COMPACTION_FREQ else "")
        configs.append({
            "dimension": "compaction_freq",
            "value": freq,
            "label": label,
            "spec": build_evidence_heavy(
                budget, compaction_freq=freq,
                scenario_id=f"evidence_heavy__compact_{freq}",
            ),
        })
    return configs


def sweep_evidence_size(budget: int) -> List[Dict[str, Any]]:
    """Vary evidence token sizes: small, default, large."""
    configs = []
    for preset_name, tokens in EVIDENCE_TOKEN_PRESETS.items():
        label = f"size={preset_name}" + (" (default)" if preset_name == "default" else "")
        configs.append({
            "dimension": "evidence_size",
            "value": preset_name,
            "label": label,
            "spec": build_evidence_heavy(
                budget, evidence_tokens=tokens,
                scenario_id=f"evidence_heavy__size_{preset_name}",
            ),
        })
    return configs


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def run_sweep(budget: int, out_dir: Path) -> List[Dict[str, Any]]:
    """Run all sweep configurations and return results."""
    all_configs = (
        sweep_page_count(budget)
        + sweep_compaction_freq(budget)
        + sweep_evidence_size(budget)
    )

    results: List[Dict[str, Any]] = []
    total = len(all_configs) * len(SWEEP_POLICIES)
    done = 0

    for cfg in all_configs:
        for policy_name in SWEEP_POLICIES:
            done += 1
            policy = POLICIES[policy_name]
            spec = cfg["spec"]

            print(f"  [{done}/{total}] {cfg['label']} / {policy_name} ...", end=" ", flush=True)
            result = run_scenario(spec, policy)

            # Save trace events.
            run_dir = out_dir / cfg["dimension"]
            run_dir.mkdir(parents=True, exist_ok=True)
            events_path = run_dir / f"{spec['scenario_id']}__{policy_name}.events.jsonl"
            with events_path.open("w", encoding="utf-8") as fh:
                for ev in result["trace_events"]:
                    fh.write(json.dumps(ev, ensure_ascii=True) + "\n")

            # Use replay pipeline for fault counting (consistent with paper)
            from clawvm_replay.replay import compute_metrics
            metrics = compute_metrics(result["trace_events"])
            explicit_faults = metrics.get("faults_explicit", {})
            total_explicit = sum(explicit_faults.values())
            thrash = metrics.get("thrash_index", 0.0)

            results.append({
                "dimension": cfg["dimension"],
                "value": cfg["value"],
                "label": cfg["label"],
                "policy": policy_name,
                "budget": budget,
                "explicit_faults": explicit_faults,
                "total_explicit": total_explicit,
                "thrash_index": thrash,
            })
            print(f"faults={total_explicit}, thrash={thrash:.4f}")

    return results


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

DIMENSION_ORDER = ["page_count", "compaction_freq", "evidence_size"]

DIMENSION_LABELS = {
    "page_count": "Page Count",
    "compaction_freq": "Compaction Frequency",
    "evidence_size": "Evidence Token Size",
}


def print_table(results: List[Dict[str, Any]]) -> None:
    """Print a sensitivity sweep table to stdout."""
    print(f"\n{'='*90}")
    print("  ClawVM Sensitivity Sweep — evidence_heavy")
    print(f"{'='*90}")

    for dim in DIMENSION_ORDER:
        dim_results = [r for r in results if r["dimension"] == dim]
        if not dim_results:
            continue

        print(f"\n  --- {DIMENSION_LABELS[dim]} ---")
        header = (
            f"  {'Value':<22} {'Policy':<20} "
            f"{'Explicit Faults':>16} {'Thrash Index':>13}"
        )
        sep = (
            f"  {'-'*22} {'-'*20} "
            f"{'-'*16} {'-'*13}"
        )
        print(header)
        print(sep)

        # Group by value to show both policies side by side.
        seen_values = []
        for r in dim_results:
            if r["value"] not in seen_values:
                seen_values.append(r["value"])

        for val in seen_values:
            val_results = [r for r in dim_results if r["value"] == val]
            for r in val_results:
                print(
                    f"  {r['label']:<22} {r['policy']:<20} "
                    f"{r['total_explicit']:>16} {r['thrash_index']:>13.4f}"
                )

    # Summary: ClawVM advantage across all configurations.
    print(f"\n  --- ClawVM Advantage Summary ---")
    header = f"  {'Dimension':<22} {'Value':<16} {'Fault Delta':>12} {'Thrash Delta':>13}"
    sep = f"  {'-'*22} {'-'*16} {'-'*12} {'-'*13}"
    print(header)
    print(sep)

    for dim in DIMENSION_ORDER:
        dim_results = [r for r in results if r["dimension"] == dim]
        seen_values = []
        for r in dim_results:
            if r["value"] not in seen_values:
                seen_values.append(r["value"])

        for val in seen_values:
            claw = [r for r in dim_results if r["value"] == val and r["policy"] == "clawvm"]
            hybrid = [r for r in dim_results if r["value"] == val and r["policy"] == "compaction_hybrid"]
            if not claw or not hybrid:
                continue
            fault_delta = hybrid[0]["total_explicit"] - claw[0]["total_explicit"]
            thrash_delta = hybrid[0]["thrash_index"] - claw[0]["thrash_index"]
            sign_f = "+" if fault_delta > 0 else ""
            sign_t = "+" if thrash_delta > 0 else ""
            print(
                f"  {DIMENSION_LABELS[dim]:<22} {str(val):<16} "
                f"{sign_f}{fault_delta:>11} {sign_t}{thrash_delta:>12.4f}"
            )

    print(f"\n  Positive deltas = ClawVM is better (fewer faults / lower thrash).")
    print(f"{'='*90}\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sensitivity sweep over evidence_heavy parameters"
    )
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="Output directory (default: runs/sweep_YYYYMMDD/)")
    parser.add_argument("--budget", type=int, default=180,
                        help="Token budget for all runs (default: 180)")
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or Path(f"runs/sweep_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    expected_runs = (4 + 4 + 3) * len(SWEEP_POLICIES)  # 11 configs x 2 policies
    print(f"Sensitivity sweep: 3 dimensions, {expected_runs} total runs @ budget={args.budget}")
    print(f"Output: {out_dir}\n")

    results = run_sweep(args.budget, out_dir)

    # Save full results as JSON.
    results_path = out_dir / "sweep_results.json"
    results_path.write_text(
        json.dumps({
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "budget": args.budget,
            "policies": SWEEP_POLICIES,
            "dimensions": DIMENSION_ORDER,
            "defaults": {
                "page_count": DEFAULT_PAGE_COUNT,
                "compaction_freq": DEFAULT_COMPACTION_FREQ,
                "evidence_tokens": DEFAULT_EVIDENCE_TOKENS,
            },
            "evidence_token_presets": EVIDENCE_TOKEN_PRESETS,
            "total_runs": len(results),
            "results": results,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    print_table(results)
    print(f"Results saved to {results_path}")


if __name__ == "__main__":
    main()
