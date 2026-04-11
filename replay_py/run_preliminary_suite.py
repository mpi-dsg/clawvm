#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the full preliminary evaluation suite (Tier-1 gates + Tier-2 policy sweeps)."""
import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict


def _run(cmd: list, cwd: Path) -> None:
    print("suite: run:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(cwd), check=True)


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _render_report(
    out_root: Path,
    tier1_report_path: Path,
    tier2_summary_path: Path,
    generated_at: str,
) -> str:
    tier1 = _load_json(tier1_report_path)
    tier2 = _load_json(tier2_summary_path)

    rows = tier2.get("rows", [])

    # Aggregate by policy for concise top-level report.
    agg = {}
    for row in rows:
        policy = str(row.get("policy"))
        d = agg.setdefault(
            policy,
            {
                "count": 0,
                "policy_controllable_faults": 0.0,
                "total_faults": 0.0,
                "thrash": 0.0,
                "duplicate_tool": 0.0,
                "flush_miss": 0.0,
                "oracle_gap": 0.0,
                "oracle_gap_count": 0,
            },
        )
        d["count"] += 1
        d["policy_controllable_faults"] += float(row.get("policy_controllable_faults", 0.0))
        d["total_faults"] += float(row.get("total_faults", 0.0))
        d["thrash"] += float(row.get("thrash_index", 0.0))
        faults = row.get("faults", {})
        d["duplicate_tool"] += float(faults.get("duplicate_tool_fault", 0.0))
        d["flush_miss"] += float(faults.get("flush_miss_fault", 0.0))

        og = row.get("oracle_gap_faults")
        if og is not None:
            d["oracle_gap"] += float(og)
            d["oracle_gap_count"] += 1

    lines = []
    lines.append("# ClawVM Preliminary Experiment Report")
    lines.append("")
    lines.append(f"Generated: {generated_at}")
    lines.append(f"Output root: {out_root}")
    lines.append("")

    lines.append("## Tier-1 Gate Summary")
    lines.append("")
    lines.append(f"- Total cases: {tier1.get('total_cases')}")
    lines.append(f"- Passed cases: {tier1.get('passed_cases')}")
    lines.append(f"- Failed cases: {tier1.get('failed_cases')}")
    lines.append(f"- All passed: {tier1.get('all_passed')}")
    lines.append("")

    lines.append("## Tier-2 Aggregate Summary By Policy")
    lines.append("")
    lines.append("| Policy | Runs | Avg Policy-Ctrl Faults | Avg Total Faults | Avg Thrash | Avg Dup. Tool | Avg Flush Miss | Avg Oracle Gap |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")

    for policy, d in sorted(agg.items()):
        c = max(int(d["count"]), 1)
        ogc = int(d["oracle_gap_count"])
        avg_oracle_gap = (d["oracle_gap"] / ogc) if ogc > 0 else 0.0
        lines.append(
            "| {policy} | {count} | {pcf:.3f} | {faults:.3f} | {thrash:.4f} | {dup:.3f} | {flush:.3f} | {og:.3f} |".format(
                policy=policy,
                count=c,
                pcf=d["policy_controllable_faults"] / c,
                faults=d["total_faults"] / c,
                thrash=d["thrash"] / c,
                dup=d["duplicate_tool"] / c,
                flush=d["flush_miss"] / c,
                og=avg_oracle_gap,
            )
        )

    lines.append("")
    lines.append("## Key Output Files")
    lines.append("")
    lines.append(f"- Tier-1 report: `{tier1_report_path}`")
    lines.append(f"- Tier-2 summary JSON: `{tier2_summary_path}`")
    lines.append(f"- Tier-2 summary CSV: `{out_root / 'tier2/results/tier2.summary.csv'}`")
    lines.append(f"- Tier-2 summary Markdown: `{out_root / 'tier2/results/tier2.summary.md'}`")
    lines.append("")

    lines.append("## Recommended Next Runs")
    lines.append("")
    lines.append("1. Add real OpenClaw traces via `discover_openclaw_state.py` + `ingest_openclaw.py` and run `run_replay.py`.")
    lines.append("2. Add Mem2ActBench input and run `mem2act_adapter.py` + `run_replay.py` to sanity-check benchmark conversion path.")
    lines.append("3. Sweep larger budget grids in Tier-2 (e.g., 140..500) and inspect oracle-gap curves in CSV output.")
    lines.append("")

    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run full preliminary ClawVM artifact suite (Tier-1 + Tier-2).")
    parser.add_argument("--out-root", required=True, help="Output root directory for suite results.")
    parser.add_argument(
        "--budgets",
        default="",
        help="Comma-separated budget list for Tier-2 (example: 180,240,300). Default: module defaults.",
    )
    parser.add_argument(
        "--policies",
        default="",
        help="Comma-separated policy list for Tier-2. Default: all policies.",
    )
    parser.add_argument("--write-run-logs", action="store_true", help="Write Tier-2 per-turn run logs.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    script_dir = Path(__file__).resolve().parent
    out_root = Path(args.out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    tier1_dir = out_root / "tier1"
    tier2_workloads_dir = out_root / "tier2" / "workloads"
    tier2_results_dir = out_root / "tier2" / "results"

    # Tier-1 generate and run.
    _run(
        [
            sys.executable,
            str(script_dir / "generate_tier1.py"),
            "--out-dir",
            str(tier1_dir),
            "--trace-prefix",
            "trace_tier1_suite",
        ],
        cwd=script_dir,
    )
    _run(
        [
            sys.executable,
            str(script_dir / "run_tier1.py"),
            "--traces-dir",
            str(tier1_dir),
            "--out-report",
            str(tier1_dir / "tier1.report.json"),
            "--write-case-metrics",
        ],
        cwd=script_dir,
    )

    # Tier-2 generate workloads and run experiments.
    _run(
        [
            sys.executable,
            str(script_dir / "generate_tier2.py"),
            "--out-dir",
            str(tier2_workloads_dir),
        ],
        cwd=script_dir,
    )

    run_cmd = [
        sys.executable,
        str(script_dir / "run_tier2.py"),
        "--workloads-dir",
        str(tier2_workloads_dir),
        "--out-dir",
        str(tier2_results_dir),
    ]

    if args.budgets.strip():
        for b in [x.strip() for x in args.budgets.split(",") if x.strip()]:
            run_cmd.extend(["--budget", b])

    if args.policies.strip():
        for p in [x.strip() for x in args.policies.split(",") if x.strip()]:
            run_cmd.extend(["--policy", p])

    if args.write_run_logs:
        run_cmd.append("--write-run-logs")

    _run(run_cmd, cwd=script_dir)

    tier1_report_path = tier1_dir / "tier1.report.json"
    tier2_summary_path = tier2_results_dir / "tier2.summary.json"
    suite_report_path = out_root / "preliminary.report.md"
    suite_manifest_path = out_root / "suite.manifest.json"

    generated_at = dt.datetime.now(dt.timezone.utc).isoformat()
    report_md = _render_report(
        out_root=out_root,
        tier1_report_path=tier1_report_path,
        tier2_summary_path=tier2_summary_path,
        generated_at=generated_at,
    )
    suite_report_path.write_text(report_md, encoding="utf-8")

    suite_manifest = {
        "generated_at": generated_at,
        "out_root": str(out_root),
        "tier1_report": str(tier1_report_path),
        "tier2_summary": str(tier2_summary_path),
        "suite_report": str(suite_report_path),
        "args": {
            "budgets": args.budgets,
            "policies": args.policies,
            "write_run_logs": args.write_run_logs,
        },
    }
    suite_manifest_path.write_text(json.dumps(suite_manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    print(f"suite: out_root={out_root}")
    print(f"suite: report={suite_report_path}")
    print(f"suite: manifest={suite_manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
