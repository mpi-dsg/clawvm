#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run deterministic replay metrics over normalized DecisionTrace JSONL."""
import argparse
from pathlib import Path

from clawvm_replay.replay import compute_metrics, read_jsonl, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run deterministic replay metrics over normalized DecisionTrace JSONL.")
    parser.add_argument("--events", required=True, help="Normalized DecisionTrace JSONL path.")
    parser.add_argument("--out", required=True, help="Output metrics JSON path.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    events_path = Path(args.events)
    out_path = Path(args.out)

    events = read_jsonl(events_path)
    metrics = compute_metrics(events)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(out_path, metrics)

    print(f"replay: events={events_path}")
    print(f"replay: total_events={metrics['event_count']} sessions={metrics['session_count']}")
    print(f"replay: total_faults={metrics['total_faults']} thrash_index={metrics['thrash_index']:.6f}")
    print(f"replay: metrics={out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
