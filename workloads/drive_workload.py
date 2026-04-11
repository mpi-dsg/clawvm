#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Drive a ClawVM workload against a live Claude Code instance.

Sends a sequence of prompts via the Claude Code CLI, with lifecycle
events (compaction, reset) interleaved, and collects the resulting
ClawVM traces for analysis.

Usage:
    python3 drive_workload.py --project-dir /path/to/project --scenario evidence_heavy
    python3 drive_workload.py --project-dir /path/to/project --scenario lifecycle_torture
    python3 drive_workload.py --project-dir /path/to/project --scenario all

Prerequisites:
    1. ClawVM hooks installed: python3 ../openclaw_hooks/install.py /path/to/project
    2. Claude Code CLI available as 'claude' on PATH.
    3. Project directory has some source files to work with.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------------

def _evidence_heavy_prompts() -> list[dict]:
    """Evidence-heavy: high tool call churn with potential duplicates."""
    return [
        {"prompt": "List all Python files in this project using the Glob tool.", "expect": "tool_calls"},
        {"prompt": "Read the README.md file and summarize what this project does.", "expect": "tool_calls"},
        {"prompt": "Search for all function definitions in the codebase.", "expect": "tool_calls"},
        {"prompt": "Read the README.md file again and tell me about the installation instructions.", "expect": "duplicate_tool"},
        {"prompt": "Search for all TODO comments in the codebase.", "expect": "tool_calls"},
        {"prompt": "Read the README.md one more time and extract the license information.", "expect": "duplicate_tool"},
        {"prompt": "List all Python files again to check if any were added.", "expect": "duplicate_tool"},
        {"prompt": "Search for all import statements across the codebase.", "expect": "tool_calls"},
    ]


def _lifecycle_torture_prompts() -> list[dict]:
    """Lifecycle torture: frequent compaction/reset with dirty state."""
    return [
        {"prompt": "Read the project files and create a mental model of the architecture.", "expect": "tool_calls"},
        {"prompt": "What are the main components? Keep track of your analysis.", "expect": "state_update"},
        {"prompt": "Read the configuration files and note any important settings.", "expect": "tool_calls"},
        {"prompt": "/compact", "expect": "compaction"},
        {"prompt": "What were we analyzing? What components did we identify?", "expect": "post_compaction"},
        {"prompt": "Continue the analysis. Read the test files to understand coverage.", "expect": "tool_calls"},
        {"prompt": "Note: the project uses pytest with fixtures. Remember this.", "expect": "state_update"},
        {"prompt": "/compact", "expect": "compaction"},
        {"prompt": "What testing framework does this project use? What did we note about it?", "expect": "post_compaction"},
        {"prompt": "Summarize everything we've learned about this project.", "expect": "synthesis"},
    ]


def _interruption_heavy_prompts() -> list[dict]:
    """Interruption-heavy: topic switching with interleaved lifecycle events."""
    return [
        {"prompt": "Let's work on two tasks. Task A: review the API code. Task B: check the docs. Start with Task A - read the API files.", "expect": "tool_calls"},
        {"prompt": "Switch to Task B - read the documentation files.", "expect": "tool_calls"},
        {"prompt": "Back to Task A - what API endpoints did we find?", "expect": "topic_switch"},
        {"prompt": "Switch to Task B again - are the docs up to date with the API?", "expect": "topic_switch"},
        {"prompt": "/compact", "expect": "compaction"},
        {"prompt": "What were our two tasks? Where did we leave off on each?", "expect": "post_compaction"},
        {"prompt": "Continue Task A. Read the API code again.", "expect": "tool_calls"},
        {"prompt": "Now Task B. Check the documentation one more time.", "expect": "tool_calls"},
    ]


SCENARIOS = {
    "evidence_heavy": _evidence_heavy_prompts,
    "lifecycle_torture": _lifecycle_torture_prompts,
    "interruption_heavy": _interruption_heavy_prompts,
}


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def run_scenario(
    project_dir: Path,
    scenario_name: str,
    prompts: list[dict],
    dry_run: bool = False,
) -> dict:
    """Run a workload scenario against Claude Code."""
    print(f"\n{'='*60}")
    print(f"Scenario: {scenario_name}")
    print(f"Project: {project_dir}")
    print(f"Prompts: {len(prompts)}")
    print(f"{'='*60}\n")

    results = {
        "scenario": scenario_name,
        "project_dir": str(project_dir),
        "prompts_total": len(prompts),
        "prompts_sent": 0,
        "errors": [],
    }

    for i, p in enumerate(prompts):
        prompt_text = p["prompt"]
        expected = p.get("expect", "")

        print(f"[{i+1}/{len(prompts)}] {prompt_text[:80]}...")
        if expected:
            print(f"         expect: {expected}")

        if dry_run:
            print(f"         [DRY RUN] skipped")
            results["prompts_sent"] += 1
            continue

        try:
            # Use claude CLI in non-interactive mode.
            proc = subprocess.run(
                ["claude", "--print", "--dangerously-skip-permissions", prompt_text],
                cwd=str(project_dir),
                capture_output=True,
                text=True,
                timeout=120,
            )
            results["prompts_sent"] += 1

            if proc.returncode != 0:
                results["errors"].append({
                    "prompt_index": i,
                    "error": proc.stderr[:500],
                })
                print(f"         [ERROR] exit={proc.returncode}")
            else:
                # Show first line of response.
                first_line = proc.stdout.strip().split("\n")[0][:100] if proc.stdout.strip() else "(empty)"
                print(f"         -> {first_line}")

            # Brief pause between prompts to avoid rate limits.
            time.sleep(1)

        except subprocess.TimeoutExpired:
            results["errors"].append({"prompt_index": i, "error": "timeout"})
            print(f"         [TIMEOUT]")
        except FileNotFoundError:
            print("Error: 'claude' CLI not found on PATH.", file=sys.stderr)
            results["errors"].append({"prompt_index": i, "error": "claude not found"})
            break

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Drive ClawVM workloads")
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--scenario", choices=list(SCENARIOS.keys()) + ["all"], default="all")
    parser.add_argument("--dry-run", action="store_true", help="Print prompts without executing")
    parser.add_argument("--collect", action="store_true", help="Run trace collection after workload")
    args = parser.parse_args()

    if not args.project_dir.is_dir():
        print(f"Error: {args.project_dir} is not a directory.", file=sys.stderr)
        sys.exit(1)

    # Check hooks installed.
    settings = args.project_dir / ".claude" / "settings.local.json"
    if not settings.exists():
        print("Warning: ClawVM hooks not installed. Run install.py first.", file=sys.stderr)
        print(f"  python3 {_ROOT_DIR}/openclaw_hooks/install.py {args.project_dir}")

    scenarios_to_run = list(SCENARIOS.keys()) if args.scenario == "all" else [args.scenario]
    all_results = []

    for name in scenarios_to_run:
        prompts = SCENARIOS[name]()
        result = run_scenario(args.project_dir, name, prompts, dry_run=args.dry_run)
        all_results.append(result)

    # Summary.
    print(f"\n{'='*60}")
    print("Summary:")
    for r in all_results:
        print(f"  {r['scenario']}: {r['prompts_sent']}/{r['prompts_total']} prompts, {len(r['errors'])} errors")
    print(f"{'='*60}")

    if args.collect and not args.dry_run:
        print("\nCollecting traces...")
        from trace_collector import collect
        collect(args.project_dir)


if __name__ == "__main__":
    main()
