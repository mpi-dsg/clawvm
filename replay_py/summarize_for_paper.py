#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate paper-ready reduction tables from Tier-2 summary CSV."""
import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List


METRICS = [
    "policy_controllable_faults",
    "total_faults",
    "fault_duplicate_tool",
    "fault_flush_miss",
    "thrash_index",
]


def _avg_by_policy(rows: List[dict], metric: str) -> Dict[str, float]:
    acc: Dict[str, float] = {}
    cnt: Dict[str, int] = {}
    for r in rows:
        p = str(r.get("policy"))
        try:
            v = float(r.get(metric, 0.0))
        except Exception:
            v = 0.0
        acc[p] = acc.get(p, 0.0) + v
        cnt[p] = cnt.get(p, 0) + 1
    out = {}
    for p, s in acc.items():
        out[p] = s / float(max(cnt.get(p, 1), 1))
    return out


def _pct_reduction(target: float, baseline: float) -> float:
    if baseline == 0:
        return 0.0
    return ((baseline - target) / baseline) * 100.0


def _load_csv(path: Path) -> List[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _render_markdown(summary: Dict[str, dict], target_policy: str, baselines: List[str]) -> str:
    lines = []
    lines.append("# Tier-2 Paper Summary")
    lines.append("")
    lines.append(f"Target policy: `{target_policy}`")
    lines.append(f"Baselines: {', '.join('`'+b+'`' for b in baselines)}")
    lines.append("")

    for metric, payload in summary.items():
        lines.append(f"## {metric}")
        lines.append("")
        lines.append("| Baseline | Baseline Avg | Target Avg | Reduction (%) |")
        lines.append("|---|---:|---:|---:|")

        target_avg = payload.get("target_avg", 0.0)
        for row in payload.get("comparisons", []):
            lines.append(
                "| {b} | {ba:.6f} | {ta:.6f} | {pct:.2f} |".format(
                    b=row["baseline"],
                    ba=row["baseline_avg"],
                    ta=target_avg,
                    pct=row["reduction_pct"],
                )
            )
        lines.append("")

    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarize Tier-2 CSV into paper-ready percentage reductions.")
    parser.add_argument("--csv", required=True, help="Path to tier2.summary.csv")
    parser.add_argument("--target-policy", default="clawvm", help="Policy to evaluate against baselines")
    parser.add_argument(
        "--baselines",
        default="compaction_hybrid,retrieval_only,retrieval_only_cached",
        help="Comma-separated baseline policies",
    )
    parser.add_argument("--out-json", required=True, help="Output JSON path")
    parser.add_argument("--out-md", required=True, help="Output Markdown path")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    csv_path = Path(args.csv)
    out_json = Path(args.out_json)
    out_md = Path(args.out_md)

    baselines = [x.strip() for x in args.baselines.split(",") if x.strip()]
    rows = _load_csv(csv_path)

    per_metric = {}
    for metric in METRICS:
        avgs = _avg_by_policy(rows, metric)
        target_avg = avgs.get(args.target_policy, 0.0)

        comparisons = []
        for b in baselines:
            b_avg = avgs.get(b, 0.0)
            comparisons.append(
                {
                    "baseline": b,
                    "baseline_avg": b_avg,
                    "target_avg": target_avg,
                    "reduction_pct": _pct_reduction(target_avg, b_avg),
                }
            )

        per_metric[metric] = {
            "target_policy": args.target_policy,
            "target_avg": target_avg,
            "comparisons": comparisons,
        }

    payload = {
        "source_csv": str(csv_path),
        "target_policy": args.target_policy,
        "baselines": baselines,
        "summary": per_metric,
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)

    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    out_md.write_text(_render_markdown(per_metric, args.target_policy, baselines), encoding="utf-8")

    print(f"paper-summary: csv={csv_path}")
    print(f"paper-summary: json={out_json}")
    print(f"paper-summary: md={out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
