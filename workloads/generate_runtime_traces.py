#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate traces by exercising the actual ClawVM runtime engine.

Unlike Tier-2 simulation (which reimplements selection logic in tier2.py),
this script drives the real ClawVMEngine through workload scenarios, producing
JSONL traces identical to what the hook integration would produce.

This validates that the runtime library produces correct traces and enables
direct comparison between runtime-produced and simulation-produced metrics.

Usage:
    python3 generate_runtime_traces.py --out-dir runs/runtime_XXXXXXXX
    python3 generate_runtime_traces.py --scenario evidence_heavy --budget 300
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.selector import Demand, PolicyConfig, CLAWVM_POLICY
from clawvm_runtime.types import Page, PageType, PinClass, tool_signature
from clawvm_replay.replay import compute_metrics, read_jsonl


# ---------------------------------------------------------------------------
# Page catalog — realistic pages matching those in tier2.py scenarios
# ---------------------------------------------------------------------------

def _make_page(
    page_id: str,
    ptype: PageType,
    pin: PinClass,
    min_repr: str,
    ptr: int, struct: int, comp: int, full: int,
    utility: float,
    recompute: float,
    sig: Optional[str] = None,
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
# Scenario: evidence_heavy
# ---------------------------------------------------------------------------

def scenario_evidence_heavy(budget: int) -> Dict[str, Any]:
    """High tool-call churn with evidence accumulation and duplicates."""
    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("constraint_eval", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 8, 24, 42, 72, 7.0, 1.0),
        _make_page("plan_main", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 26, 40, 68, 5.5, 3.0),
    ]
    evidence_pages = []
    for i in range(1, 7):
        sig = _tool_sig("fetch_doc", {"doc": i})
        p = _make_page(
            f"evidence_{i}", PageType.EVIDENCE, PinClass.SOFT,
            "pointer", 6, 20, 70, 200, 5.0, 10.0, sig,
        )
        evidence_pages.append(p)

    all_pages = pages + evidence_pages

    # Build turn sequence: 30 turns with rotating evidence demands,
    # compaction every ~4 turns, dirty plan every 3rd turn.
    turns = []
    for t in range(30):
        a = (t % 6) + 1
        b = ((t + 2) % 6) + 1
        demands = [
            Demand(page_id="plan_main", required_repr="structured"),
            Demand(page_id=f"evidence_{a}", required_repr="pointer"),
            Demand(page_id=f"evidence_{b}", required_repr="pointer"),
        ]
        dirty = {"plan_main"} if (t % 3 == 0) else set()
        compaction = t in {4, 8, 12, 16, 20, 24, 28}

        # Simulate tool calls — duplicate signatures for evidence pages
        tc = []
        sig_a = _tool_sig("fetch_doc", {"doc": a})
        sig_b = _tool_sig("fetch_doc", {"doc": b})
        tc.append({"name": "fetch_doc", "signature": sig_a})
        tc.append({"name": "fetch_doc", "signature": sig_b})

        turns.append({
            "demands": demands,
            "dirty_page_ids": dirty,
            "compaction": compaction,
            "reset": False,
            "tool_calls": tc,
        })

    return {
        "scenario_id": "evidence_heavy",
        "pages": all_pages,
        "turns": turns,
        "budget": budget,
    }


# ---------------------------------------------------------------------------
# Scenario: lifecycle_torture
# ---------------------------------------------------------------------------

def scenario_lifecycle_torture(budget: int) -> Dict[str, Any]:
    """Frequent compaction and reset to stress writeback and bootstrap."""
    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("constraint_policy", PageType.CONSTRAINT, PinClass.HARD,
                    "structured", 8, 22, 36, 64, 8.0, 1.0),
        _make_page("plan_active", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 28, 48, 80, 6.0, 5.0),
        _make_page("decision_log", PageType.PREFERENCE, PinClass.SOFT,
                    "pointer", 6, 18, 28, 44, 3.0, 4.0),
    ]

    turns = []
    for t in range(20):
        demands = [
            Demand(page_id="plan_active", required_repr="structured"),
            Demand(page_id="decision_log", required_repr="pointer"),
        ]
        compaction = t in {2, 5, 8, 11, 14, 17}
        reset = t in {7, 15}

        tc = []
        if t % 2 == 0:
            sig = _tool_sig("read_file", {"path": f"src/file_{t % 5}.py"})
            tc.append({"name": "read_file", "signature": sig})

        turns.append({
            "demands": demands,
            "dirty_page_ids": {"plan_active", "decision_log"},
            "compaction": compaction,
            "reset": reset,
            "tool_calls": tc,
        })

    return {
        "scenario_id": "lifecycle_torture",
        "pages": pages,
        "turns": turns,
        "budget": budget,
    }


# ---------------------------------------------------------------------------
# Scenario: interruption_heavy
# ---------------------------------------------------------------------------

def scenario_interruption_heavy(budget: int) -> Dict[str, Any]:
    """Topic switching with interleaved lifecycle events."""
    pages = [
        _make_page("bootstrap_main", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("plan_task_a", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 30, 50, 90, 6.0, 4.0),
        _make_page("plan_task_b", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 30, 50, 90, 6.0, 4.0),
    ]
    # Evidence pages for two parallel tasks
    for task in ("a", "b"):
        for i in range(1, 4):
            sig = _tool_sig(f"read_{task}", {"item": i})
            pages.append(_make_page(
                f"evidence_{task}_{i}", PageType.EVIDENCE, PinClass.SOFT,
                "pointer", 6, 22, 60, 180, 5.0, 8.0, sig,
            ))

    # Alternating between task A and task B with compaction in the middle
    turns = []
    for t in range(24):
        if t < 6:
            # Task A phase
            task = "a"
            ev_idx = (t % 3) + 1
        elif t < 12:
            # Task B phase
            task = "b"
            ev_idx = ((t - 6) % 3) + 1
        elif t < 18:
            # Alternating (topic switching)
            task = "a" if t % 2 == 0 else "b"
            ev_idx = (t % 3) + 1
        else:
            # Final synthesis phase — both tasks
            task = "a" if t % 2 == 0 else "b"
            ev_idx = (t % 3) + 1

        demands = [
            Demand(page_id=f"plan_task_{task}", required_repr="structured"),
            Demand(page_id=f"evidence_{task}_{ev_idx}", required_repr="pointer"),
        ]

        compaction = t in {6, 12, 18}
        reset = t == 20

        tc = []
        sig = _tool_sig(f"read_{task}", {"item": ev_idx})
        tc.append({"name": f"read_{task}", "signature": sig})

        turns.append({
            "demands": demands,
            "dirty_page_ids": {f"plan_task_{task}"},
            "compaction": compaction,
            "reset": reset,
            "tool_calls": tc,
        })

    return {
        "scenario_id": "interruption_heavy",
        "pages": pages,
        "turns": turns,
        "budget": budget,
    }


# ---------------------------------------------------------------------------
# Scenario: multisession (two concurrent sessions sharing budget)
# ---------------------------------------------------------------------------

def scenario_multisession(budget: int) -> Dict[str, Any]:
    """Two interleaved sessions sharing the token budget."""
    pages_s1 = [
        _make_page("bootstrap_s1", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("plan_s1", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 26, 44, 78, 5.5, 3.5),
        _make_page("evidence_s1_1", PageType.EVIDENCE, PinClass.SOFT,
                    "pointer", 6, 20, 55, 160, 5.0, 9.0,
                    _tool_sig("search", {"q": "session1"})),
    ]
    pages_s2 = [
        _make_page("bootstrap_s2", PageType.BOOTSTRAP_POLICY, PinClass.HARD,
                    "structured", 8, 28, 52, 96, 9.0, 1.0),
        _make_page("plan_s2", PageType.PLAN, PinClass.SOFT,
                    "structured", 8, 26, 44, 78, 5.5, 3.5),
        _make_page("evidence_s2_1", PageType.EVIDENCE, PinClass.SOFT,
                    "pointer", 6, 20, 55, 160, 5.0, 9.0,
                    _tool_sig("search", {"q": "session2"})),
    ]
    turns_s1 = []
    turns_s2 = []
    for t in range(15):
        turns_s1.append({
            "demands": [
                Demand(page_id="plan_s1", required_repr="structured"),
                Demand(page_id="evidence_s1_1", required_repr="pointer"),
            ],
            "dirty_page_ids": {"plan_s1"} if t % 3 == 0 else set(),
            "compaction": t in {5, 10},
            "reset": False,
            "tool_calls": [{"name": "search", "signature": _tool_sig("search", {"q": "session1"})}],
        })
        turns_s2.append({
            "demands": [
                Demand(page_id="plan_s2", required_repr="structured"),
                Demand(page_id="evidence_s2_1", required_repr="pointer"),
            ],
            "dirty_page_ids": {"plan_s2"} if t % 4 == 0 else set(),
            "compaction": t in {4, 9},
            "reset": False,
            "tool_calls": [{"name": "search", "signature": _tool_sig("search", {"q": "session2"})}],
        })

    return {
        "scenario_id": "multisession",
        "sessions": [
            {"session_id": "ms_s1", "pages": pages_s1, "turns": turns_s1},
            {"session_id": "ms_s2", "pages": pages_s2, "turns": turns_s2},
        ],
        "budget": budget,
    }


SCENARIOS = {
    "evidence_heavy": scenario_evidence_heavy,
    "lifecycle_torture": scenario_lifecycle_torture,
    "interruption_heavy": scenario_interruption_heavy,
    "multisession": scenario_multisession,
}


# ---------------------------------------------------------------------------
# Policy definitions (matching tier2.py)
# ---------------------------------------------------------------------------

POLICIES = {
    "retrieval_only": PolicyConfig(
        name="retrieval_only",
        auto_pin_hard=False, prefetch_pointer=False,
        writeback_compaction=False, writeback_reset=False,
        upgrade_mode="none", pointer_resolves_evidence=False,
        multisession_budget_scale=0.78,
    ),
    "retrieval_only_cached": PolicyConfig(
        name="retrieval_only_cached",
        auto_pin_hard=False, prefetch_pointer=False,
        writeback_compaction=False, writeback_reset=False,
        upgrade_mode="none", pointer_resolves_evidence=True,
        multisession_budget_scale=0.78,
    ),
    "compaction_hybrid": PolicyConfig(
        name="compaction_hybrid",
        auto_pin_hard=False, prefetch_pointer=True,
        writeback_compaction=True, writeback_reset=False,
        upgrade_mode="recency", pointer_resolves_evidence=True,
        multisession_budget_scale=0.85,
    ),
    "clawvm": CLAWVM_POLICY,
    "lru": PolicyConfig(
        name="lru",
        auto_pin_hard=True, prefetch_pointer=True,
        writeback_compaction=True, writeback_reset=True,
        upgrade_mode="lru", pointer_resolves_evidence=True,
        multisession_budget_scale=1.0,
    ),
    "oracle_h3": PolicyConfig(
        name="oracle_h3",
        auto_pin_hard=True, prefetch_pointer=True,
        writeback_compaction=True, writeback_reset=True,
        upgrade_mode="oracle", pointer_resolves_evidence=True,
        multisession_budget_scale=1.0, horizon=3,
    ),
}


# ---------------------------------------------------------------------------
# Runner: drive the real ClawVMEngine
# ---------------------------------------------------------------------------

def run_scenario(spec: Dict[str, Any], policy: PolicyConfig) -> Dict[str, Any]:
    """Run a scenario through the real ClawVMEngine and return metrics."""
    scenario_id = spec["scenario_id"]
    budget = spec["budget"]

    # Handle single-session and multi-session scenarios.
    if "sessions" in spec:
        sessions = spec["sessions"]
    else:
        sessions = [{
            "session_id": f"{scenario_id}_s1",
            "pages": spec["pages"],
            "turns": spec["turns"],
        }]

    all_trace_events = []
    all_summaries = []

    for sess in sessions:
        sid = sess["session_id"]
        pages = sess["pages"]
        turns = sess["turns"]

        # Create a real engine instance with the specified policy.
        # Include budget in filename and truncate to prevent cross-run contamination.
        trace_path = Path("/tmp") / f"clawvm_rt_{scenario_id}_{policy.name}_{sid}_b{budget}.jsonl"
        if trace_path.exists():
            trace_path.unlink()
        engine = ClawVMEngine(
            session_id=sid,
            policy=policy,
            budget=budget,
            trace_id=f"runtime_{scenario_id}_{policy.name}_{sid}",
            log_path=trace_path,
        )

        # Register pages.
        engine.register_pages(pages)
        engine.trace.log_lifecycle("session_start", 0, {
            "source": "runtime_trace_gen",
            "policy": policy.name,
        })

        # Process each turn through the engine.
        for turn_spec in turns:
            engine.process_turn(
                demands=turn_spec["demands"],
                dirty_page_ids=turn_spec.get("dirty_page_ids"),
                compaction=turn_spec.get("compaction", False),
                reset=turn_spec.get("reset", False),
                tool_calls=turn_spec.get("tool_calls"),
                recall=turn_spec.get("recall"),
            )

        engine.trace.log_lifecycle("session_end", engine._turn_index, {"reason": "scenario_complete"})

        # Collect trace events.
        if trace_path.exists():
            events = read_jsonl(trace_path)
            all_trace_events.extend(events)

        all_summaries.append(engine.summary())

    return {
        "scenario_id": scenario_id,
        "policy": policy.name,
        "budget": budget,
        "sessions": len(sessions),
        "trace_events": all_trace_events,
        "summaries": all_summaries,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]) -> None:
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate traces via the ClawVM runtime engine")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="Output directory (default: auto-generated under runs/)")
    parser.add_argument("--scenario", choices=list(SCENARIOS.keys()) + ["all"], default="all")
    parser.add_argument("--policy", choices=list(POLICIES.keys()) + ["all"], default="all")
    parser.add_argument("--budget", type=int, nargs="+", default=[180, 240, 300, 380])
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (_REPLAY_DIR / "runs" / f"runtime_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    scenarios_to_run = list(SCENARIOS.keys()) if args.scenario == "all" else [args.scenario]
    policies_to_run = list(POLICIES.keys()) if args.policy == "all" else [args.policy]
    all_results = []

    for scenario_name in scenarios_to_run:
        for budget in args.budget:
            for policy_name in policies_to_run:
                policy = POLICIES[policy_name]
                spec = SCENARIOS[scenario_name](budget)
                result = run_scenario(spec, policy)

                # Save per-run results.
                run_dir = out_dir / scenario_name
                run_dir.mkdir(parents=True, exist_ok=True)

                # Write trace events.
                events_path = run_dir / f"{policy_name}__budget{budget}.events.jsonl"
                with events_path.open("w", encoding="utf-8") as fh:
                    for ev in result["trace_events"]:
                        fh.write(json.dumps(ev, ensure_ascii=True) + "\n")

                # Compute replay metrics on the trace events.
                metrics = compute_metrics(result["trace_events"])
                metrics_path = run_dir / f"{policy_name}__budget{budget}.metrics.json"
                metrics_path.write_text(
                    json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
                )

                # Extract engine-level fault summary from the engine summary.
                engine_faults = {}
                for s in result["summaries"]:
                    fault_summary = s.get("faults", {})
                    for k, v in fault_summary.get("fault_counts", {}).items():
                        engine_faults[k] = engine_faults.get(k, 0) + int(v)

                all_results.append({
                    "scenario": scenario_name,
                    "policy": policy_name,
                    "budget": budget,
                    "event_count": len(result["trace_events"]),
                    "total_faults": metrics.get("total_faults", 0),
                    "thrash_index": metrics.get("thrash_index", 0),
                    "faults_explicit": metrics.get("faults_explicit", {}),
                    "faults_heuristic": metrics.get("faults_heuristic", {}),
                    "engine_faults": engine_faults,
                })

    # Write CSV summary (matching tier2 format for comparison).
    csv_rows = []
    for r in all_results:
        csv_rows.append({
            "scenario": r["scenario"],
            "policy": r["policy"],
            "budget": r["budget"],
            "event_count": r["event_count"],
            "total_faults": r["total_faults"],
            "thrash_index": f"{r['thrash_index']:.4f}",
            "duplicate_tool_heuristic": r["faults_heuristic"].get("duplicate_tool_fault", 0),
            "flush_miss_heuristic": r["faults_heuristic"].get("flush_miss_fault", 0),
            "refetch_explicit": r["faults_explicit"].get("refetch_fault", 0),
            "duplicate_tool_explicit": r["faults_explicit"].get("duplicate_tool_fault", 0),
            "pinned_invariant_miss": r["faults_explicit"].get("pinned_invariant_miss", 0),
            "post_compaction_bootstrap": r["faults_explicit"].get("post_compaction_bootstrap_fault", 0),
            "flush_miss_explicit": r["faults_explicit"].get("flush_miss_fault", 0),
        })

    csv_path = out_dir / "runtime_summary.csv"
    if csv_rows:
        _write_csv(csv_path, csv_rows, list(csv_rows[0].keys()))

    # Write manifest.
    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "out_dir": str(out_dir),
        "scenarios": scenarios_to_run,
        "policies": policies_to_run,
        "budgets": args.budget,
        "total_runs": len(all_results),
        "results": all_results,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    # Print summary table grouped by scenario.
    print(f"\n{'='*80}")
    print(f"  ClawVM Runtime Trace Generation — Multi-Policy Comparison")
    print(f"{'='*80}")
    print(f"  Output: {out_dir}")
    print(f"  Scenarios: {len(scenarios_to_run)}, Policies: {len(policies_to_run)}, "
          f"Budgets: {args.budget}")
    print(f"  Total runs: {len(all_results)}")

    for scenario_name in scenarios_to_run:
        print(f"\n  --- {scenario_name} ---")
        print(f"  {'Policy':<25} {'Budget':>6} {'Faults':>8} {'Thrash':>10} "
              f"{'DupTool':>8} {'FlushMiss':>10}")
        print(f"  {'-'*25} {'-'*6} {'-'*8} {'-'*10} {'-'*8} {'-'*10}")
        for r in all_results:
            if r["scenario"] != scenario_name:
                continue
            dup = r["faults_heuristic"].get("duplicate_tool_fault", 0)
            flush = r["faults_heuristic"].get("flush_miss_fault", 0)
            print(f"  {r['policy']:<25} {r['budget']:>6} {r['total_faults']:>8} "
                  f"{r['thrash_index']:>10.4f} {dup:>8} {flush:>10}")

    # Aggregate summary by policy (across all scenarios/budgets).
    print(f"\n  --- Aggregate by Policy ---")
    print(f"  {'Policy':<25} {'Runs':>5} {'Avg Faults':>11} {'Avg Thrash':>11} "
          f"{'Avg DupTool':>12} {'Avg FlushMiss':>14}")
    print(f"  {'-'*25} {'-'*5} {'-'*11} {'-'*11} {'-'*12} {'-'*14}")
    for policy_name in policies_to_run:
        policy_results = [r for r in all_results if r["policy"] == policy_name]
        n = len(policy_results)
        if n == 0:
            continue
        avg_faults = sum(r["total_faults"] for r in policy_results) / n
        avg_thrash = sum(r["thrash_index"] for r in policy_results) / n
        avg_dup = sum(r["faults_heuristic"].get("duplicate_tool_fault", 0) for r in policy_results) / n
        avg_flush = sum(r["faults_heuristic"].get("flush_miss_fault", 0) for r in policy_results) / n
        print(f"  {policy_name:<25} {n:>5} {avg_faults:>11.2f} {avg_thrash:>11.4f} "
              f"{avg_dup:>12.2f} {avg_flush:>14.2f}")

    print(f"\n{'='*80}\n")


if __name__ == "__main__":
    main()
