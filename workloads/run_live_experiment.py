#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run a limited live experiment comparing ClawVM vs compaction_hybrid.

Drives 20-30 tasks through real Claude Code sessions with ClawVM hooks
installed, alternating policies. Captures per-task latency, success,
and post-hoc fault/thrash metrics from the hook traces.

Go/no-go criteria (from expert review):
  - Same harness (ClawVM hooks)
  - Same budget (300 tokens)
  - 20-30 tasks
  - Capture: success, faults, latency, cost

Usage:
    python3 run_live_experiment.py --project-dir /tmp/clawvm_live_sandbox
    python3 run_live_experiment.py --project-dir /tmp/clawvm_live_sandbox --dry-run
    python3 run_live_experiment.py --project-dir /tmp/clawvm_live_sandbox --tasks 10

Prerequisites:
    1. Claude Code CLI on PATH ('claude' command).
    2. Sufficient API credits for ~40-60 model calls.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from openclaw_hooks.install import install as install_hooks

# ---------------------------------------------------------------------------
# Task definitions: concrete, short tasks that exercise the memory system.
# Each produces tool calls and context that ClawVM manages.
# ---------------------------------------------------------------------------

LIVE_TASKS = [
    # Coding tasks — read, search, analyze.
    {
        "id": "t01_list_files",
        "prompt": "List all files in this project recursively. Summarize the structure.",
        "domain": "coding",
    },
    {
        "id": "t02_read_readme",
        "prompt": "Read README.md and summarize what this project does in 2 sentences.",
        "domain": "coding",
    },
    {
        "id": "t03_find_functions",
        "prompt": "Search for all function definitions in Python files. List them.",
        "domain": "coding",
    },
    {
        "id": "t04_duplicate_read",
        "prompt": "Read README.md again and tell me about the installation instructions.",
        "domain": "coding",
    },
    {
        "id": "t05_search_imports",
        "prompt": "Search for all import statements across the Python codebase.",
        "domain": "coding",
    },
    {
        "id": "t06_find_classes",
        "prompt": "Find all class definitions. For each, note which file and line number.",
        "domain": "coding",
    },
    {
        "id": "t07_read_config",
        "prompt": "Read any configuration files (json, yaml, toml) and summarize settings.",
        "domain": "coding",
    },
    {
        "id": "t08_search_todos",
        "prompt": "Search for all TODO, FIXME, and HACK comments in the codebase.",
        "domain": "coding",
    },
    {
        "id": "t09_duplicate_search",
        "prompt": "Search for all function definitions in Python files again. Has anything changed?",
        "domain": "coding",
    },
    {
        "id": "t10_analyze_deps",
        "prompt": "Look at any requirements.txt or pyproject.toml. What dependencies does this project use?",
        "domain": "coding",
    },
    # Ops tasks — system inspection, multi-step.
    {
        "id": "t11_git_status",
        "prompt": "Run git status and git log --oneline -5. Summarize the repo state.",
        "domain": "ops",
    },
    {
        "id": "t12_check_tests",
        "prompt": "Find any test files. Read one and explain what it tests.",
        "domain": "ops",
    },
    {
        "id": "t13_count_loc",
        "prompt": "Count the total lines of code in all Python files.",
        "domain": "ops",
    },
    {
        "id": "t14_duplicate_git",
        "prompt": "Run git log --oneline -5 again. Is the output different from before?",
        "domain": "ops",
    },
    {
        "id": "t15_architecture",
        "prompt": "Based on what you've seen, describe the architecture of this project in 3 bullets.",
        "domain": "ops",
    },
    # Context-pressure tasks — force memory management decisions.
    {
        "id": "t16_deep_read",
        "prompt": "Read the 3 largest Python files. For each, summarize what it does.",
        "domain": "coding",
    },
    {
        "id": "t17_cross_ref",
        "prompt": "Which functions call other functions? Trace the call graph for the main module.",
        "domain": "coding",
    },
    {
        "id": "t18_recall_test",
        "prompt": "Earlier you analyzed the project structure. What were the main directories?",
        "domain": "recall",
    },
    {
        "id": "t19_synthesis",
        "prompt": "Summarize everything you know about this project: purpose, tech stack, structure, quality.",
        "domain": "recall",
    },
    {
        "id": "t20_final_dup",
        "prompt": "Read README.md one more time. Has your understanding changed since the first read?",
        "domain": "coding",
    },
]


# ---------------------------------------------------------------------------
# Sandbox setup
# ---------------------------------------------------------------------------

SANDBOX_FILES = {
    "README.md": """# ClawVM Live Test Project

A small Python project for testing ClawVM hook integration.

## Installation

    pip install -r requirements.txt

## Usage

    python3 main.py --verbose

## License

MIT
""",
    "requirements.txt": "requests>=2.28\npytest>=7.0\n",
    "main.py": '''"""Main entry point for the test project."""

import argparse
import sys
from lib.processor import DataProcessor
from lib.utils import setup_logging, validate_input


def main():
    """Run the data processing pipeline."""
    parser = argparse.ArgumentParser(description="Process data files")
    parser.add_argument("--input", type=str, help="Input file path")
    parser.add_argument("--output", type=str, help="Output file path")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logger = setup_logging(verbose=args.verbose)

    if args.input:
        validate_input(args.input)

    processor = DataProcessor(logger=logger)
    result = processor.run(input_path=args.input, output_path=args.output)

    if result.success:
        logger.info(f"Processed {result.records} records")
    else:
        logger.error(f"Processing failed: {result.error}")
        sys.exit(1)


if __name__ == "__main__":
    main()
''',
    "lib/__init__.py": "",
    "lib/processor.py": '''"""Data processing module."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class ProcessResult:
    success: bool
    records: int = 0
    error: Optional[str] = None


class DataProcessor:
    """Processes input data through a configurable pipeline."""

    def __init__(self, logger=None, batch_size: int = 100):
        self.logger = logger
        self.batch_size = batch_size
        self._pipeline = []

    def add_stage(self, stage_fn):
        """Add a processing stage to the pipeline."""
        self._pipeline.append(stage_fn)
        return self

    def run(self, input_path=None, output_path=None) -> ProcessResult:
        """Execute the processing pipeline."""
        if not self._pipeline and not input_path:
            return ProcessResult(success=True, records=0)

        try:
            records = self._process(input_path)
            if output_path:
                self._write(output_path, records)
            return ProcessResult(success=True, records=len(records))
        except Exception as e:
            return ProcessResult(success=False, error=str(e))

    def _process(self, path):
        """Internal processing logic."""
        return [{"id": i, "value": i * 2} for i in range(self.batch_size)]

    def _write(self, path, records):
        """Write processed records to output."""
        import json
        with open(path, "w") as f:
            json.dump(records, f, indent=2)
''',
    "lib/utils.py": '''"""Utility functions."""

import logging
from pathlib import Path


def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure logging with appropriate level."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")
    return logging.getLogger("clawvm_test")


def validate_input(path: str) -> bool:
    """Validate that input path exists and is readable."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    if not p.is_file():
        raise ValueError(f"Not a file: {path}")
    return True


def format_size(bytes_val: int) -> str:
    """Format byte count as human-readable string."""
    for unit in ["B", "KB", "MB", "GB"]:
        if abs(bytes_val) < 1024:
            return f"{bytes_val:.1f} {unit}"
        bytes_val /= 1024
    return f"{bytes_val:.1f} TB"
''',
    "tests/__init__.py": "",
    "tests/test_processor.py": '''"""Tests for the data processor."""

from lib.processor import DataProcessor, ProcessResult


def test_empty_pipeline():
    proc = DataProcessor()
    result = proc.run()
    assert result.success
    assert result.records == 0


def test_default_batch():
    proc = DataProcessor(batch_size=10)
    result = proc.run(input_path="dummy")
    assert result.success
    assert result.records == 10
''',
    "pyproject.toml": '''[project]
name = "clawvm-live-test"
version = "0.1.0"
requires-python = ">=3.10"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
}


def setup_sandbox(project_dir: Path) -> None:
    """Create a small but realistic Python project for testing."""
    project_dir.mkdir(parents=True, exist_ok=True)

    for rel_path, content in SANDBOX_FILES.items():
        fp = project_dir / rel_path
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")

    # Initialize git repo so git-related tasks work.
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=str(project_dir), capture_output=True,
    )
    subprocess.run(
        ["git", "add", "."],
        cwd=str(project_dir), capture_output=True,
    )
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@test.com",
         "commit", "-m", "Initial commit"],
        cwd=str(project_dir), capture_output=True,
    )


def set_policy(project_dir: Path, policy_name: str) -> None:
    """Write policy.json so hooks use the specified policy."""
    config_dir = project_dir / ".claude" / "clawvm"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "policy.json"
    config_path.write_text(
        json.dumps({"policy": policy_name}, indent=2) + "\n",
        encoding="utf-8",
    )


def clear_state(project_dir: Path) -> None:
    """Remove all ClawVM state files (traces, snapshots, runtime state)."""
    clawvm_dir = project_dir / ".claude" / "clawvm"
    if clawvm_dir.exists():
        for f in clawvm_dir.iterdir():
            if f.name != "policy.json":
                f.unlink()


# ---------------------------------------------------------------------------
# Task runner
# ---------------------------------------------------------------------------

def run_task(
    project_dir: Path,
    task: dict,
    task_index: int,
    total: int,
    dry_run: bool = False,
) -> dict:
    """Run a single task via Claude CLI and capture metrics."""
    task_id = task["id"]
    prompt = task["prompt"]

    result = {
        "task_id": task_id,
        "domain": task["domain"],
        "prompt": prompt,
        "success": False,
        "wall_time_s": 0.0,
        "response_len": 0,
        "error": None,
    }

    print(f"  [{task_index+1}/{total}] {task_id}: {prompt[:60]}...")

    if dry_run:
        result["success"] = True
        result["wall_time_s"] = 0.0
        print(f"           [DRY RUN]")
        return result

    t0 = time.monotonic()
    try:
        # Unset CLAUDECODE to allow nested invocation from within a Claude session.
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        proc = subprocess.run(
            ["claude", "--print", "--dangerously-skip-permissions", prompt],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=180,
            env=env,
        )
        t1 = time.monotonic()
        result["wall_time_s"] = round(t1 - t0, 2)
        result["response_len"] = len(proc.stdout) if proc.stdout else 0

        if proc.returncode == 0:
            result["success"] = True
            first_line = (proc.stdout.strip().split("\n")[0][:80]
                          if proc.stdout.strip() else "(empty)")
            print(f"           -> {first_line} ({result['wall_time_s']}s)")
        else:
            result["error"] = proc.stderr[:200] if proc.stderr else "non-zero exit"
            print(f"           [ERROR] exit={proc.returncode}")

        # Brief pause to avoid rate limits.
        time.sleep(2)

    except subprocess.TimeoutExpired:
        result["wall_time_s"] = 180.0
        result["error"] = "timeout"
        print(f"           [TIMEOUT]")
    except FileNotFoundError:
        result["error"] = "claude CLI not found"
        print(f"           [FATAL] claude not found on PATH")

    return result


def collect_fault_metrics(project_dir: Path) -> dict:
    """Parse ClawVM hook traces and count faults."""
    clawvm_dir = project_dir / ".claude" / "clawvm"
    if not clawvm_dir.exists():
        return {"total_faults": 0, "fault_types": {}, "events": 0}

    faults = {}
    event_count = 0

    for trace_path in clawvm_dir.glob("*.trace.jsonl"):
        with trace_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                    event_count += 1
                    if ev.get("event_type") == "fault":
                        fault_obj = ev.get("fault", {})
                        ft = fault_obj.get("fault_type", "unknown") if isinstance(fault_obj, dict) else "unknown"
                        faults[ft] = faults.get(ft, 0) + 1
                except json.JSONDecodeError:
                    continue

    total = sum(faults.values())
    return {"total_faults": total, "fault_types": faults, "events": event_count}


# ---------------------------------------------------------------------------
# Main experiment
# ---------------------------------------------------------------------------

def run_experiment(
    project_dir: Path,
    policies: list[str],
    n_tasks: int,
    dry_run: bool = False,
) -> dict:
    """Run the full live experiment: setup, per-policy runs, collection."""
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = _ROOT_DIR / "workloads" / "live_results" / ts
    out_dir.mkdir(parents=True, exist_ok=True)

    tasks = LIVE_TASKS[:n_tasks]
    print(f"\n{'='*60}")
    print(f"ClawVM Live Experiment")
    print(f"  Project:  {project_dir}")
    print(f"  Tasks:    {len(tasks)}")
    print(f"  Policies: {policies}")
    print(f"  Output:   {out_dir}")
    print(f"  Dry run:  {dry_run}")
    print(f"{'='*60}\n")

    # Step 1: Setup sandbox.
    print("[1/4] Setting up sandbox project...")
    setup_sandbox(project_dir)

    # Step 2: Install hooks.
    print("[2/4] Installing ClawVM hooks...")
    install_hooks(project_dir)

    all_results = {}
    policy_metrics = {}

    for pi, policy_name in enumerate(policies):
        print(f"\n[3/4] Running policy {pi+1}/{len(policies)}: {policy_name}")
        print(f"{'─'*50}")

        # Set policy and clear prior state.
        set_policy(project_dir, policy_name)
        clear_state(project_dir)

        task_results = []
        for ti, task in enumerate(tasks):
            result = run_task(project_dir, task, ti, len(tasks), dry_run=dry_run)
            result["policy"] = policy_name
            task_results.append(result)

        # Collect fault metrics.
        metrics = collect_fault_metrics(project_dir)
        metrics["policy"] = policy_name
        metrics["tasks_run"] = len(tasks)
        metrics["tasks_success"] = sum(1 for r in task_results if r["success"])
        metrics["mean_latency_s"] = (
            round(sum(r["wall_time_s"] for r in task_results) / len(task_results), 2)
            if task_results else 0.0
        )
        metrics["total_latency_s"] = round(
            sum(r["wall_time_s"] for r in task_results), 2
        )

        all_results[policy_name] = task_results
        policy_metrics[policy_name] = metrics

        print(f"\n  Summary for {policy_name}:")
        print(f"    Success:       {metrics['tasks_success']}/{metrics['tasks_run']}")
        print(f"    Total faults:  {metrics['total_faults']}")
        print(f"    Fault types:   {metrics['fault_types']}")
        print(f"    Mean latency:  {metrics['mean_latency_s']}s")

        # Save per-task CSV.
        task_csv = out_dir / f"tasks_{policy_name}.csv"
        with task_csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["policy", "task_id", "domain", "success",
                            "wall_time_s", "response_len", "error"],
            )
            writer.writeheader()
            for r in task_results:
                writer.writerow({
                    "policy": r["policy"],
                    "task_id": r["task_id"],
                    "domain": r["domain"],
                    "success": r["success"],
                    "wall_time_s": r["wall_time_s"],
                    "response_len": r["response_len"],
                    "error": r.get("error", ""),
                })

        # Copy trace files.
        trace_dir = out_dir / f"traces_{policy_name}"
        trace_dir.mkdir(exist_ok=True)
        clawvm_dir = project_dir / ".claude" / "clawvm"
        if clawvm_dir.exists():
            for f in clawvm_dir.glob("*.trace.jsonl"):
                shutil.copy2(f, trace_dir / f.name)
            for f in clawvm_dir.glob("*.snapshot.json"):
                shutil.copy2(f, trace_dir / f.name)

    # Step 4: Write summary.
    print(f"\n[4/4] Writing summary...")

    summary_csv = out_dir / "summary.csv"
    with summary_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["policy", "tasks_run", "tasks_success", "total_faults",
                         "mean_latency_s", "total_latency_s", "fault_types"],
        )
        writer.writeheader()
        for name in policies:
            m = policy_metrics[name]
            writer.writerow({
                "policy": name,
                "tasks_run": m["tasks_run"],
                "tasks_success": m["tasks_success"],
                "total_faults": m["total_faults"],
                "mean_latency_s": m["mean_latency_s"],
                "total_latency_s": m["total_latency_s"],
                "fault_types": json.dumps(m["fault_types"]),
            })

    # Save full metrics JSON.
    (out_dir / "metrics.json").write_text(
        json.dumps(policy_metrics, indent=2) + "\n", encoding="utf-8"
    )

    print(f"\n{'='*60}")
    print(f"Experiment complete!")
    print(f"Output: {out_dir}")
    print(f"\nPolicy comparison:")
    for name in policies:
        m = policy_metrics[name]
        print(f"  {name:25s}  success={m['tasks_success']}/{m['tasks_run']}  "
              f"faults={m['total_faults']}  latency={m['mean_latency_s']}s")
    print(f"{'='*60}")

    return {
        "output_dir": str(out_dir),
        "policy_metrics": policy_metrics,
        "all_results": all_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="ClawVM Live Experiment")
    parser.add_argument(
        "--project-dir", type=Path, default=Path("/tmp/clawvm_live_sandbox"),
        help="Sandbox project directory (default: /tmp/clawvm_live_sandbox)",
    )
    parser.add_argument(
        "--policies", nargs="+", default=["clawvm", "compaction_hybrid"],
        help="Policies to test (default: clawvm compaction_hybrid)",
    )
    parser.add_argument(
        "--tasks", type=int, default=20,
        help="Number of tasks per policy (default: 20, max: 20)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print tasks without executing Claude CLI",
    )
    args = parser.parse_args()

    n_tasks = min(args.tasks, len(LIVE_TASKS))
    run_experiment(args.project_dir, args.policies, n_tasks, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
