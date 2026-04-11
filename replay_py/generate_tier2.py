#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate deterministic Tier-2 synthetic workload specifications."""
import argparse
import datetime as dt
from pathlib import Path

from clawvm_replay.tier2 import DEFAULT_BUDGETS, generate_tier2_workloads, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate deterministic Tier-2 synthetic workload specifications.")
    parser.add_argument("--out-dir", required=True, help="Output directory for workload JSON files.")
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

    workloads = generate_tier2_workloads()
    selected = args.scenario if args.scenario else list(workloads.keys())

    unknown = [name for name in selected if name not in workloads]
    if unknown:
        raise SystemExit(f"tier2-generate: unknown scenarios: {', '.join(unknown)}")

    index = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "default_budgets": DEFAULT_BUDGETS,
        "scenarios": [],
    }

    for name in selected:
        workload = workloads[name]
        workload_id = str(workload.get("workload_id"))
        path = out_dir / f"{workload_id}.workload.json"
        write_json(path, workload)

        index["scenarios"].append(
            {
                "name": name,
                "workload_id": workload_id,
                "path": str(path),
                "sessions": len(workload.get("sessions", [])),
                "turns_total": sum(len(s.get("turns", [])) for s in workload.get("sessions", [])),
            }
        )

    index_path = out_dir / "tier2.index.json"
    write_json(index_path, index)

    print(f"tier2-generate: scenarios={len(index['scenarios'])}")
    print(f"tier2-generate: index={index_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
