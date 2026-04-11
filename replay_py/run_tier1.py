#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Execute Tier-1 lifecycle assertion gates over generated traces."""
import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from clawvm_replay.replay import compute_metrics, read_jsonl, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Tier-1 lifecycle regression assertions over generated traces.")
    parser.add_argument("--traces-dir", required=True, help="Directory containing *.events.jsonl and *.assertions.json")
    parser.add_argument("--out-report", required=True, help="Output JSON report path")
    parser.add_argument("--write-case-metrics", action="store_true", help="Write <trace_id>.metrics.json files")
    return parser.parse_args()


def _get_path(obj: Dict[str, Any], dotted: str) -> Tuple[bool, Any]:
    cur: Any = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _compare(actual: Any, op: str, expected: Any) -> bool:
    if op == "==":
        return actual == expected
    if op == "!=":
        return actual != expected

    # Numeric operators.
    try:
        a = float(actual)
        b = float(expected)
    except Exception:
        return False

    if op == ">=":
        return a >= b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == "<":
        return a < b
    return False


def _evaluate_checks(metrics: Dict[str, Any], checks: List[Dict[str, Any]]) -> Tuple[bool, List[Dict[str, Any]]]:
    results = []
    all_pass = True

    for check in checks:
        path = str(check.get("path", ""))
        op = str(check.get("op", ""))
        expected = check.get("value")
        description = str(check.get("description", ""))

        found, actual = _get_path(metrics, path)
        passed = found and _compare(actual, op, expected)
        if not passed:
            all_pass = False

        results.append(
            {
                "path": path,
                "op": op,
                "expected": expected,
                "actual": actual if found else "<missing>",
                "passed": passed,
                "description": description,
            }
        )

    return all_pass, results


def main() -> int:
    args = parse_args()
    traces_dir = Path(args.traces_dir)
    out_report = Path(args.out_report)

    assertion_files = sorted(traces_dir.glob("*.assertions.json"))
    if not assertion_files:
        raise SystemExit("tier1: no *.assertions.json files found")

    cases = []
    passed_count = 0

    for assertion_path in assertion_files:
        assertions = json.loads(assertion_path.read_text(encoding="utf-8"))
        trace_id = str(assertions.get("trace_id"))
        checks = assertions.get("checks", [])

        events_path = traces_dir / f"{trace_id}.events.jsonl"
        if not events_path.exists():
            case = {
                "trace_id": trace_id,
                "events": str(events_path),
                "assertions": str(assertion_path),
                "passed": False,
                "error": "missing events file",
            }
            cases.append(case)
            continue

        events = read_jsonl(events_path)
        metrics = compute_metrics(events)

        passed, results = _evaluate_checks(metrics, checks)
        if passed:
            passed_count += 1

        case = {
            "trace_id": trace_id,
            "events": str(events_path),
            "assertions": str(assertion_path),
            "passed": passed,
            "checks": results,
            "summary": {
                "total_faults": metrics.get("total_faults"),
                "thrash_index": metrics.get("thrash_index"),
                "writeback_rejected_total": metrics.get("writeback_rejected_total"),
            },
        }
        cases.append(case)

        if args.write_case_metrics:
            metrics_path = traces_dir / f"{trace_id}.metrics.json"
            write_json(metrics_path, metrics)

    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_cases": len(cases),
        "passed_cases": passed_count,
        "failed_cases": len(cases) - passed_count,
        "all_passed": passed_count == len(cases),
        "cases": cases,
    }

    out_report.parent.mkdir(parents=True, exist_ok=True)
    write_json(out_report, report)

    print(f"tier1: total={report['total_cases']} passed={report['passed_cases']} failed={report['failed_cases']}")
    print(f"tier1: report={out_report}")

    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
