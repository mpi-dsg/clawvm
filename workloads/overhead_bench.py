#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""ClawVM process_turn() overhead microbenchmark.

Measures per-turn latency and peak memory of the ClawVM runtime engine
across multiple scenarios with repeated trials.

Usage:
    python3 overhead_bench.py
    python3 overhead_bench.py --reps 20 --budget 240
    python3 overhead_bench.py --out results/overhead.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.selector import CLAWVM_POLICY, Demand
from clawvm_runtime.types import Page, PageType, PinClass
from generate_runtime_traces import (
    scenario_evidence_heavy,
    scenario_lifecycle_torture,
    scenario_multisession,
)


# ---------------------------------------------------------------------------
# Percentile helper
# ---------------------------------------------------------------------------

def _percentile(data: List[float], pct: float) -> float:
    """Return the pct-th percentile of sorted data using linear interpolation."""
    if not data:
        return 0.0
    s = sorted(data)
    k = (len(s) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    frac = k - lo
    return s[lo] + frac * (s[hi] - s[lo])


# ---------------------------------------------------------------------------
# Single-session benchmark runner
# ---------------------------------------------------------------------------

def _bench_single_session(
    pages: List[Page],
    turns: List[Dict[str, Any]],
    budget: int,
    session_id: str = "bench",
) -> Dict[str, Any]:
    """Run one session, timing each process_turn() call individually.

    Returns per-turn latencies (ns) and total wall time (ns).
    """
    engine = ClawVMEngine(
        session_id=session_id,
        policy=CLAWVM_POLICY,
        budget=budget,
        trace_id=f"bench_{session_id}",
        log_path=None,
    )
    engine.register_pages(pages)

    turn_latencies_ns: List[int] = []

    t0 = time.perf_counter_ns()
    for turn_spec in turns:
        t_start = time.perf_counter_ns()
        engine.process_turn(
            demands=turn_spec["demands"],
            dirty_page_ids=turn_spec.get("dirty_page_ids"),
            compaction=turn_spec.get("compaction", False),
            reset=turn_spec.get("reset", False),
            tool_calls=turn_spec.get("tool_calls"),
            recall=turn_spec.get("recall"),
        )
        t_end = time.perf_counter_ns()
        turn_latencies_ns.append(t_end - t_start)
    t1 = time.perf_counter_ns()

    return {
        "turn_latencies_ns": turn_latencies_ns,
        "total_ns": t1 - t0,
    }


# ---------------------------------------------------------------------------
# Multi-session benchmark runner (for multisession scenario)
# ---------------------------------------------------------------------------

def _bench_multisession(
    spec: Dict[str, Any],
) -> Dict[str, Any]:
    """Run interleaved multi-session scenario, timing each turn individually.

    Interleaves turns round-robin across sessions, same as the real engine
    would process them under shared budget pressure.
    """
    budget = spec["budget"]
    sessions = spec["sessions"]

    engines: List[ClawVMEngine] = []
    session_turns: List[List[Dict[str, Any]]] = []

    for sess in sessions:
        sid = sess["session_id"]
        eng = ClawVMEngine(
            session_id=sid,
            policy=CLAWVM_POLICY,
            budget=budget,
            trace_id=f"bench_{sid}",
            log_path=None,
        )
        eng.register_pages(sess["pages"])
        engines.append(eng)
        session_turns.append(sess["turns"])

    turn_latencies_ns: List[int] = []
    max_turns = max(len(t) for t in session_turns)

    t0 = time.perf_counter_ns()
    for turn_idx in range(max_turns):
        for eng_idx, eng in enumerate(engines):
            turns = session_turns[eng_idx]
            if turn_idx >= len(turns):
                continue
            turn_spec = turns[turn_idx]

            t_start = time.perf_counter_ns()
            eng.process_turn(
                demands=turn_spec["demands"],
                dirty_page_ids=turn_spec.get("dirty_page_ids"),
                compaction=turn_spec.get("compaction", False),
                reset=turn_spec.get("reset", False),
                tool_calls=turn_spec.get("tool_calls"),
                recall=turn_spec.get("recall"),
            )
            t_end = time.perf_counter_ns()
            turn_latencies_ns.append(t_end - t_start)
    t1 = time.perf_counter_ns()

    return {
        "turn_latencies_ns": turn_latencies_ns,
        "total_ns": t1 - t0,
    }


# ---------------------------------------------------------------------------
# Scenario definitions for benchmarking
# ---------------------------------------------------------------------------

BENCH_SCENARIOS = {
    "evidence_heavy": {
        "builder": scenario_evidence_heavy,
        "kind": "single",
        "desc": "30 turns, 9 pages",
    },
    "lifecycle_torture": {
        "builder": scenario_lifecycle_torture,
        "kind": "single",
        "desc": "20 turns, 4 pages",
    },
    "multisession": {
        "builder": scenario_multisession,
        "kind": "multi",
        "desc": "2x15 turns, 6 pages",
    },
}


# ---------------------------------------------------------------------------
# Aggregate stats across repetitions
# ---------------------------------------------------------------------------

def _compute_stats(
    all_turn_latencies_ns: List[List[int]],
    all_total_ns: List[int],
    peak_mem_bytes: int,
) -> Dict[str, Any]:
    """Aggregate per-turn and total latency stats across repetitions."""
    # Flatten all per-turn latencies across reps, convert to microseconds.
    flat_us = [ns / 1_000.0 for run in all_turn_latencies_ns for ns in run]
    total_ms = [ns / 1_000_000.0 for ns in all_total_ns]

    return {
        "per_turn_us": {
            "mean": statistics.mean(flat_us) if flat_us else 0.0,
            "median": statistics.median(flat_us) if flat_us else 0.0,
            "p95": _percentile(flat_us, 95),
            "p99": _percentile(flat_us, 99),
            "min": min(flat_us) if flat_us else 0.0,
            "max": max(flat_us) if flat_us else 0.0,
            "stdev": statistics.stdev(flat_us) if len(flat_us) > 1 else 0.0,
            "count": len(flat_us),
        },
        "total_ms": {
            "mean": statistics.mean(total_ms) if total_ms else 0.0,
            "median": statistics.median(total_ms) if total_ms else 0.0,
            "min": min(total_ms) if total_ms else 0.0,
            "max": max(total_ms) if total_ms else 0.0,
        },
        "peak_memory_kb": peak_mem_bytes / 1024.0,
    }


# ---------------------------------------------------------------------------
# Main benchmark loop
# ---------------------------------------------------------------------------

def run_bench(budget: int, reps: int) -> Dict[str, Any]:
    """Run all scenarios and return structured results."""
    results: Dict[str, Any] = {
        "budget": budget,
        "reps": reps,
        "policy": CLAWVM_POLICY.name,
        "scenarios": {},
    }

    for name, cfg in BENCH_SCENARIOS.items():
        spec = cfg["builder"](budget)
        all_turn_latencies: List[List[int]] = []
        all_total: List[int] = []

        # Warmup: one untimed run to stabilize caches / JIT.
        if cfg["kind"] == "single":
            _bench_single_session(spec["pages"], spec["turns"], budget)
        else:
            _bench_multisession(spec)

        # Memory measurement: one traced run.
        tracemalloc.start()
        if cfg["kind"] == "single":
            _bench_single_session(spec["pages"], spec["turns"], budget)
        else:
            _bench_multisession(spec)
        _, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Timed repetitions.
        for _ in range(reps):
            # Rebuild spec each rep for a clean engine state.
            spec = cfg["builder"](budget)
            if cfg["kind"] == "single":
                r = _bench_single_session(spec["pages"], spec["turns"], budget)
            else:
                r = _bench_multisession(spec)
            all_turn_latencies.append(r["turn_latencies_ns"])
            all_total.append(r["total_ns"])

        stats = _compute_stats(all_turn_latencies, all_total, peak_mem)

        n_pages = len(spec["pages"]) if "pages" in spec else sum(
            len(s["pages"]) for s in spec["sessions"]
        )
        n_turns = len(spec["turns"]) if "turns" in spec else sum(
            len(s["turns"]) for s in spec["sessions"]
        )

        results["scenarios"][name] = {
            "description": cfg["desc"],
            "pages": n_pages,
            "turns": n_turns,
            **stats,
        }

    return results


def _print_report(results: Dict[str, Any]) -> None:
    """Pretty-print the benchmark results to stdout."""
    print()
    print("=" * 70)
    print("  ClawVM Overhead Microbenchmark")
    print("=" * 70)

    for name, s in results["scenarios"].items():
        pt = s["per_turn_us"]
        tt = s["total_ms"]
        print()
        print(f"  Scenario: {name}, Budget: {results['budget']}, "
              f"Pages: {s['pages']}, Turns: {s['turns']}")
        print(f"  Repetitions: {results['reps']}")
        print()
        print("  Per-turn latency (us):")
        print(f"    Mean:   {pt['mean']:.1f}")
        print(f"    Median: {pt['median']:.1f}")
        print(f"    P95:    {pt['p95']:.1f}")
        print(f"    P99:    {pt['p99']:.1f}")
        print()
        print(f"  Full scenario (ms): {tt['mean']:.1f}")
        print(f"  Peak memory (KB): {s['peak_memory_kb']:.1f}")

    print()
    print("=" * 70)
    print()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="ClawVM process_turn() overhead microbenchmark",
    )
    parser.add_argument(
        "--budget", type=int, default=300,
        help="Token budget (default: 300)",
    )
    parser.add_argument(
        "--reps", type=int, default=10,
        help="Number of timed repetitions (default: 10)",
    )
    parser.add_argument(
        "--out", type=Path, default=None,
        help="Path to save JSON results (default: stdout only)",
    )
    args = parser.parse_args()

    results = run_bench(budget=args.budget, reps=args.reps)
    _print_report(results)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(results, indent=2) + "\n", encoding="utf-8",
        )
        print(f"  Results saved to {args.out}")
        print()


if __name__ == "__main__":
    main()
