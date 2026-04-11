#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Analyze collected live traces and produce comparison with synthetic results.

Reads collected ClawVM traces from a live run, computes replay metrics,
and generates a side-by-side comparison with the synthetic Tier-2 results.

Usage:
    python3 analyze_live_traces.py --live-dir runs/live_XXXXXXXX/ --synthetic-csv runs/paper_XXXXXXXX/tier2/results/tier2.summary.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from clawvm_replay.replay import compute_metrics, read_jsonl


def load_synthetic(csv_path: Path) -> dict:
    """Load synthetic Tier-2 results from CSV."""
    rows = []
    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            rows.append(row)

    # Aggregate by policy.
    by_policy: dict = {}
    for row in rows:
        policy = row.get("policy", "")
        if policy not in by_policy:
            by_policy[policy] = {"total_faults": [], "thrash_index": []}
        by_policy[policy]["total_faults"].append(float(row.get("total_faults", 0)))
        by_policy[policy]["thrash_index"].append(float(row.get("thrash_index", 0)))

    summary = {}
    for policy, data in by_policy.items():
        n = len(data["total_faults"])
        summary[policy] = {
            "avg_faults": sum(data["total_faults"]) / n if n else 0,
            "avg_thrash": sum(data["thrash_index"]) / n if n else 0,
            "n": n,
        }
    return summary


def analyze_live(live_dir: Path) -> dict:
    """Compute metrics from a live trace collection."""
    events_path = live_dir / "trace.events.jsonl"
    if not events_path.exists():
        print(f"Error: {events_path} not found.", file=sys.stderr)
        sys.exit(1)

    events = read_jsonl(events_path)
    metrics = compute_metrics(events)

    return {
        "event_count": metrics.get("event_count", 0),
        "total_faults": metrics.get("total_faults", 0),
        "thrash_index": metrics.get("thrash_index", 0),
        "faults_explicit": metrics.get("faults_explicit", {}),
        "faults_heuristic": metrics.get("faults_heuristic", {}),
        "writeback_rejected_total": metrics.get("writeback_rejected_total", 0),
    }


def print_comparison(live: dict, synthetic: dict) -> None:
    """Print side-by-side comparison of live vs synthetic results."""
    print("\n" + "=" * 70)
    print("  ClawVM: Live Trace vs Synthetic Evaluation Comparison")
    print("=" * 70)

    print(f"\n  Live trace: {live['event_count']} events")
    print(f"  Live faults: {live['total_faults']} total")
    print(f"  Live thrash: {live['thrash_index']:.4f}")

    print(f"\n  {'Policy':<25} {'Synth Avg Faults':>16} {'Synth Avg Thrash':>16}")
    print(f"  {'-'*25} {'-'*16} {'-'*16}")
    for policy in ["retrieval_only", "retrieval_only_cached", "compaction_hybrid", "clawvm", "oracle_h3"]:
        if policy in synthetic:
            s = synthetic[policy]
            marker = " ← live comparison" if policy == "clawvm" else ""
            print(f"  {policy:<25} {s['avg_faults']:>16.2f} {s['avg_thrash']:>16.4f}{marker}")

    if "clawvm" in synthetic:
        synth_clawvm = synthetic["clawvm"]
        print(f"\n  Live vs Synthetic ClawVM:")
        print(f"    Synthetic avg faults: {synth_clawvm['avg_faults']:.2f}")
        print(f"    Live faults:          {live['total_faults']}")
        print(f"    Synthetic avg thrash: {synth_clawvm['avg_thrash']:.4f}")
        print(f"    Live thrash:          {live['thrash_index']:.4f}")

    print(f"\n  Live fault breakdown:")
    for ft, count in live.get("faults_explicit", {}).items():
        if count > 0:
            print(f"    {ft}: {count}")
    for ft, count in live.get("faults_heuristic", {}).items():
        if count > 0:
            print(f"    {ft} (heuristic): {count}")

    print("=" * 70 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare live and synthetic traces")
    parser.add_argument("--live-dir", type=Path, required=True)
    parser.add_argument("--synthetic-csv", type=Path, default=None)
    args = parser.parse_args()

    live = analyze_live(args.live_dir)

    if args.synthetic_csv and args.synthetic_csv.exists():
        synthetic = load_synthetic(args.synthetic_csv)
        print_comparison(live, synthetic)
    else:
        print(f"\nLive trace analysis:")
        print(f"  Events: {live['event_count']}")
        print(f"  Total faults: {live['total_faults']}")
        print(f"  Thrash index: {live['thrash_index']:.4f}")
        print(f"  Explicit faults: {json.dumps(live['faults_explicit'])}")
        print(f"  Heuristic faults: {json.dumps(live['faults_heuristic'])}")

    # Write analysis JSON.
    out_path = args.live_dir / "analysis.json"
    analysis = {"live": live}
    if args.synthetic_csv and args.synthetic_csv.exists():
        analysis["synthetic"] = load_synthetic(args.synthetic_csv)
    out_path.write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")
    print(f"Analysis written to {out_path}")


if __name__ == "__main__":
    main()
