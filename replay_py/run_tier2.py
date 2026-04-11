#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run Tier-2 policy sweeps across synthetic workloads and budget configurations."""
import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from clawvm_replay.tier2 import (
    DEFAULT_BUDGETS,
    POLICIES,
    render_markdown_summary,
    simulate_workload,
    summarize_with_oracle_gap,
    write_csv,
    write_json,
    write_jsonl,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Tier-2 synthetic workload experiments across policies and budgets.")
    parser.add_argument("--workloads-dir", required=True, help="Directory containing *.workload.json files.")
    parser.add_argument("--out-dir", required=True, help="Output directory for experiment results.")
    parser.add_argument(
        "--policy",
        action="append",
        default=[],
        help="Policy name (repeatable). Default: all policies in tier2 module.",
    )
    parser.add_argument(
        "--budget",
        action="append",
        default=[],
        help="Token budget (repeatable). Default from tier2 module.",
    )
    parser.add_argument("--write-run-logs", action="store_true", help="Write per-run turn logs as JSONL.")
    return parser.parse_args()


def _load_workloads(workloads_dir: Path) -> List[Dict[str, Any]]:
    files = sorted(workloads_dir.glob("*.workload.json"))
    if not files:
        raise SystemExit("tier2-run: no *.workload.json files found")

    out = []
    for path in files:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _flatten_for_csv(row: Dict[str, Any]) -> Dict[str, Any]:
    faults = row.get("faults", {})
    writeback = row.get("writeback", {})
    return {
        "workload_id": row.get("workload_id"),
        "policy": row.get("policy"),
        "budget": row.get("budget"),
        "turns": row.get("turns"),
        "demands": row.get("demands"),
        "hits": row.get("hits"),
        "hit_rate": row.get("hit_rate"),
        "token_usage_total": row.get("token_usage_total"),
        "avg_tokens_per_turn": row.get("avg_tokens_per_turn"),
        "tool_calls_total": row.get("tool_calls_total"),
        "total_faults": row.get("total_faults"),
        "policy_controllable_faults": row.get("policy_controllable_faults"),
        "thrash_index": row.get("thrash_index"),
        "quality_proxy": row.get("quality_proxy"),
        "fault_refetch": faults.get("refetch_fault", 0),
        "fault_duplicate_tool": faults.get("duplicate_tool_fault", 0),
        "fault_pinned_invariant": faults.get("pinned_invariant_miss", 0),
        "fault_post_compaction_bootstrap": faults.get("post_compaction_bootstrap_fault", 0),
        "fault_silent_recall": faults.get("silent_recall_fault", 0),
        "fault_flush_miss": faults.get("flush_miss_fault", 0),
        "writeback_commit_events": writeback.get("commit_events", 0),
        "writeback_committed_dirty_pages": writeback.get("committed_dirty_pages", 0),
        "writeback_miss_events": writeback.get("miss_events", 0),
        "oracle_faults": row.get("oracle_faults"),
        "oracle_gap_faults": row.get("oracle_gap_faults"),
        "oracle_gap_thrash": row.get("oracle_gap_thrash"),
    }


def main() -> int:
    args = parse_args()
    workloads_dir = Path(args.workloads_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    policies = args.policy if args.policy else list(POLICIES.keys())
    unknown_policies = [p for p in policies if p not in POLICIES]
    if unknown_policies:
        raise SystemExit(f"tier2-run: unknown policies: {', '.join(unknown_policies)}")

    if args.budget:
        budgets = []
        for b in args.budget:
            try:
                budgets.append(int(b))
            except Exception:
                raise SystemExit(f"tier2-run: invalid budget value: {b}")
    else:
        budgets = list(DEFAULT_BUDGETS)

    workloads = _load_workloads(workloads_dir)

    all_results: List[Dict[str, Any]] = []

    for workload in workloads:
        workload_id = str(workload.get("workload_id", "unknown"))
        for budget in budgets:
            for policy in policies:
                metrics, run_log = simulate_workload(workload=workload, policy_name=policy, budget=budget)

                run_dir = out_dir / workload_id
                run_dir.mkdir(parents=True, exist_ok=True)

                metrics_path = run_dir / f"{policy}__budget{budget}.metrics.json"
                write_json(metrics_path, metrics)

                if args.write_run_logs:
                    log_path = run_dir / f"{policy}__budget{budget}.runlog.jsonl"
                    write_jsonl(log_path, run_log)

                all_results.append(metrics)

    summarized = summarize_with_oracle_gap(all_results, oracle_policy="oracle_h3")

    summary_json = out_dir / "tier2.summary.json"
    summary_csv = out_dir / "tier2.summary.csv"
    summary_md = out_dir / "tier2.summary.md"

    write_json(
        summary_json,
        {
            "policies": policies,
            "budgets": budgets,
            "result_count": len(summarized),
            "rows": summarized,
        },
    )

    flattened = [_flatten_for_csv(r) for r in summarized]
    fieldnames = list(flattened[0].keys()) if flattened else []
    if flattened:
        write_csv(summary_csv, flattened, fieldnames)
        summary_md.write_text(render_markdown_summary(summarized), encoding="utf-8")
    else:
        summary_csv.write_text("", encoding="utf-8")
        summary_md.write_text("", encoding="utf-8")

    print(f"tier2-run: workloads={len(workloads)} policies={len(policies)} budgets={len(budgets)}")
    print(f"tier2-run: rows={len(summarized)}")
    print(f"tier2-run: summary_json={summary_json}")
    print(f"tier2-run: summary_csv={summary_csv}")
    print(f"tier2-run: summary_md={summary_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
