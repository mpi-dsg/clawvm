#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate deterministic Tier-1 lifecycle regression traces and assertions."""
import argparse
import datetime as dt
from pathlib import Path

from clawvm_replay.tier1 import SCENARIOS, generate_selected_scenarios, write_json, write_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate deterministic Tier-1 lifecycle regression traces.")
    parser.add_argument("--out-dir", required=True, help="Output directory for generated traces.")
    parser.add_argument("--trace-prefix", default="trace_tier1", help="Trace-id prefix.")
    parser.add_argument(
        "--scenario",
        action="append",
        default=[],
        help="Scenario name to generate (repeatable). Default: all scenarios.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    selected = args.scenario if args.scenario else list(SCENARIOS.keys())
    unknown = [name for name in selected if name not in SCENARIOS]
    if unknown:
        raise SystemExit(f"tier1: unknown scenarios: {', '.join(unknown)}")

    generated = generate_selected_scenarios(trace_prefix=args.trace_prefix, names=selected)

    index = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "trace_prefix": args.trace_prefix,
        "scenarios": [],
    }

    for name, payload in generated.items():
        trace_id = payload["trace_id"]
        events = payload["events"]
        assertions = payload["assertions"]

        events_path = out_dir / f"{trace_id}.events.jsonl"
        assertions_path = out_dir / f"{trace_id}.assertions.json"
        manifest_path = out_dir / f"{trace_id}.manifest.json"

        write_jsonl(events_path, events)
        write_json(assertions_path, assertions)
        write_json(
            manifest_path,
            {
                "trace_id": trace_id,
                "scenario": name,
                "event_count": len(events),
                "assertion_count": len(assertions.get("checks", [])),
                "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            },
        )

        index["scenarios"].append(
            {
                "name": name,
                "trace_id": trace_id,
                "events": str(events_path),
                "assertions": str(assertions_path),
                "manifest": str(manifest_path),
            }
        )

    index_path = out_dir / "tier1.index.json"
    write_json(index_path, index)

    print(f"tier1: generated={len(index['scenarios'])} scenarios")
    print(f"tier1: index={index_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
