#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Convert real Claude Code session transcripts into ClawVM workload specs.

Reads a .jsonl transcript from ~/.claude/projects/ and produces a workload
specification compatible with generate_runtime_traces.py, mapping real tool
calls and conversation structure into ClawVM pages and demands.

Lifecycle boundaries (compaction, reset) are heuristically inserted because
real transcripts do not expose harness-level lifecycle metadata. Compaction
is injected every ~8 turns and reset at ~60% of the session. These are
approximations based on observed OpenClaw behavior, not ground truth.

The 12 real-session traces used in the paper (Section 5.3, RQ3) were
converted from private Claude Code transcripts that cannot be redistributed.
To reproduce RQ3, point --transcript at your own session transcripts.

Usage:
    python3 convert_transcripts.py --transcript PATH --out-dir runs/real_traces/
    python3 convert_transcripts.py --auto 3  # auto-pick 3 diverse sessions
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_ROOT_DIR = Path(__file__).resolve().parent.parent
_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.selector import CLAWVM_POLICY, Demand, PolicyConfig
from clawvm_runtime.types import Page, PageType, PinClass, tool_signature
from clawvm_replay.replay import compute_metrics, read_jsonl


# ---------------------------------------------------------------------------
# Transcript parsing
# ---------------------------------------------------------------------------

def parse_transcript(path: Path) -> List[Dict[str, Any]]:
    """Parse a Claude Code .jsonl transcript into a list of turn records."""
    records = []
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def extract_turns(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract per-turn info: tool calls, files read/edited, user messages."""
    turns = []
    current_turn: Dict[str, Any] = {
        "tool_calls": [],
        "files_touched": set(),
        "has_user_msg": False,
        "turn_idx": 0,
    }
    turn_idx = 0

    for rec in records:
        rtype = rec.get("type")

        if rtype == "user":
            # New user turn — flush previous
            if current_turn["tool_calls"] or current_turn["has_user_msg"]:
                current_turn["files_touched"] = list(current_turn["files_touched"])
                turns.append(current_turn)
                turn_idx += 1
            current_turn = {
                "tool_calls": [],
                "files_touched": set(),
                "has_user_msg": True,
                "turn_idx": turn_idx,
            }

        elif rtype == "assistant" and "message" in rec:
            content = rec["message"].get("content", [])
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    name = block.get("name", "unknown")
                    inp = block.get("input", {})
                    sig = _canonical_sig(name, inp)
                    current_turn["tool_calls"].append({
                        "name": name,
                        "signature": sig,
                        "input_summary": _summarize_input(name, inp),
                    })
                    # Track files
                    for key in ("file_path", "path", "command"):
                        val = inp.get(key, "")
                        if isinstance(val, str) and "/" in val:
                            current_turn["files_touched"].add(val[:80])

    # Flush last turn
    if current_turn["tool_calls"] or current_turn["has_user_msg"]:
        current_turn["files_touched"] = list(current_turn["files_touched"])
        turns.append(current_turn)

    return turns


def _canonical_sig(name: str, inp: Dict[str, Any]) -> str:
    """Produce a canonical tool signature for deduplication."""
    key_parts = [name]
    for k in sorted(inp.keys()):
        v = inp[k]
        if isinstance(v, str) and len(v) > 100:
            v = v[:100]
        key_parts.append(f"{k}={v}")
    raw = "|".join(key_parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _summarize_input(name: str, inp: Dict[str, Any]) -> str:
    """Short summary of tool input for labeling."""
    if name in ("Read", "Glob", "Grep"):
        return inp.get("file_path", inp.get("pattern", ""))[:60]
    if name == "Bash":
        cmd = inp.get("command", "")
        return cmd[:60]
    if name in ("Edit", "Write"):
        return inp.get("file_path", "")[:60]
    return str(list(inp.keys()))[:60]


# ---------------------------------------------------------------------------
# Workload spec generation
# ---------------------------------------------------------------------------

def turns_to_workload(
    turns: List[Dict[str, Any]],
    session_name: str,
    budget: int = 300,
    max_turns: int = 40,
) -> Dict[str, Any]:
    """Convert parsed turns into a ClawVM workload specification."""
    # Limit to max_turns for tractability
    turns = turns[:max_turns]

    # Build page catalog from observed patterns
    pages = []

    # Always have bootstrap and plan pages
    pages.append(Page(
        page_id="bootstrap_main",
        type=PageType.BOOTSTRAP_POLICY,
        pin_class=PinClass.HARD,
        min_repr="structured",
        tokens={"pointer": 8, "structured": 28, "compressed": 52, "full": 96},
        base_utility=9.0,
        recompute_cost=1.0,
    ))
    pages.append(Page(
        page_id="plan_active",
        type=PageType.PLAN,
        pin_class=PinClass.SOFT,
        min_repr="structured",
        tokens={"pointer": 8, "structured": 26, "compressed": 44, "full": 78},
        base_utility=6.0,
        recompute_cost=3.5,
    ))

    # Collect unique tool signatures across all turns
    all_sigs: Dict[str, Dict[str, Any]] = {}
    for turn in turns:
        for tc in turn["tool_calls"]:
            sig = tc["signature"]
            if sig not in all_sigs:
                all_sigs[sig] = {
                    "name": tc["name"],
                    "summary": tc.get("input_summary", ""),
                    "count": 0,
                }
            all_sigs[sig]["count"] += 1

    # Create evidence pages for unique tool signatures (up to 12)
    sig_to_page: Dict[str, str] = {}
    for idx, (sig, info) in enumerate(
        sorted(all_sigs.items(), key=lambda x: x[1]["count"], reverse=True)[:12]
    ):
        page_id = f"evidence_{info['name'].lower()}_{idx}"
        sig_to_page[sig] = page_id
        # Token sizes vary by tool type
        if info["name"] in ("Read", "Bash"):
            tokens = {"pointer": 6, "structured": 22, "compressed": 80, "full": 240}
            recompute = 8.0
        elif info["name"] in ("Edit", "Write"):
            tokens = {"pointer": 6, "structured": 20, "compressed": 60, "full": 180}
            recompute = 12.0
        else:
            tokens = {"pointer": 6, "structured": 18, "compressed": 50, "full": 150}
            recompute = 6.0

        pages.append(Page(
            page_id=page_id,
            type=PageType.EVIDENCE,
            pin_class=PinClass.SOFT,
            min_repr="pointer",
            tokens=tokens,
            base_utility=5.0,
            recompute_cost=recompute,
            tool_signature=sig,
        ))

    # Build turn sequence
    workload_turns = []
    for t_idx, turn in enumerate(turns):
        demands = [
            Demand(page_id="plan_active", required_repr="structured"),
        ]

        # Add evidence demands for tool calls in this turn
        tc_specs = []
        for tc in turn["tool_calls"]:
            sig = tc["signature"]
            if sig in sig_to_page:
                demands.append(Demand(
                    page_id=sig_to_page[sig],
                    required_repr="pointer",
                ))
            tc_specs.append({"name": tc["name"], "signature": sig})

        # Dirty pages: plan is dirty every 3rd turn (user provides new instructions)
        dirty = set()
        if turn.get("has_user_msg") and t_idx % 3 == 0:
            dirty.add("plan_active")

        # Compaction heuristic: every ~8 turns (mimics real compaction frequency)
        compaction = (t_idx > 0 and t_idx % 8 == 0)
        # Reset at ~60% through (mimics mid-session reset)
        reset = (t_idx == int(len(turns) * 0.6))

        workload_turns.append({
            "demands": demands,
            "dirty_page_ids": dirty,
            "compaction": compaction,
            "reset": reset,
            "tool_calls": tc_specs,
        })

    return {
        "scenario_id": f"real_{session_name}",
        "pages": pages,
        "turns": workload_turns,
        "budget": budget,
        "metadata": {
            "source": "claude_code_transcript",
            "original_turns": len(turns),
            "unique_tools": len(all_sigs),
            "evidence_pages": len(sig_to_page),
        },
    }


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

POLICIES = None  # Lazy import

def _get_policies():
    global POLICIES
    if POLICIES is None:
        from generate_runtime_traces import POLICIES as P
        POLICIES = P
    return POLICIES


def run_workload(spec: Dict[str, Any], policy: PolicyConfig) -> Dict[str, Any]:
    """Run a converted workload through the ClawVM engine."""
    from generate_runtime_traces import run_scenario
    return run_scenario(spec, policy)


def process_transcript(
    transcript_path: Path,
    session_name: str,
    out_dir: Path,
    budget: int = 300,
    max_turns: int = 40,
) -> Dict[str, Any]:
    """Full pipeline: parse transcript -> build workload -> run all policies."""
    policies = _get_policies()

    records = parse_transcript(transcript_path)
    turns = extract_turns(records)

    print(f"\n  {session_name}: {len(records)} records, {len(turns)} turns, "
          f"{sum(len(t['tool_calls']) for t in turns)} tool calls")

    spec = turns_to_workload(turns, session_name, budget=budget, max_turns=max_turns)

    # Save workload spec (without Page objects — serialize key fields)
    spec_serializable = {
        "scenario_id": spec["scenario_id"],
        "budget": spec["budget"],
        "metadata": spec["metadata"],
        "page_count": len(spec["pages"]),
        "turn_count": len(spec["turns"]),
    }
    spec_path = out_dir / f"{session_name}_spec.json"
    spec_path.write_text(json.dumps(spec_serializable, indent=2) + "\n")

    results = []
    for policy_name, policy in policies.items():
        result = run_workload(spec, policy)

        # Save trace
        run_dir = out_dir / session_name
        run_dir.mkdir(parents=True, exist_ok=True)
        events_path = run_dir / f"{policy_name}.events.jsonl"
        with events_path.open("w") as fh:
            for ev in result["trace_events"]:
                fh.write(json.dumps(ev) + "\n")

        metrics = compute_metrics(result["trace_events"])

        results.append({
            "session": session_name,
            "policy": policy_name,
            "budget": budget,
            "turns": len(spec["turns"]),
            "total_faults": metrics.get("total_faults", 0),
            "thrash_index": metrics.get("thrash_index", 0),
            "faults_explicit": metrics.get("faults_explicit", {}),
            "faults_heuristic": metrics.get("faults_heuristic", {}),
        })

    return {
        "session": session_name,
        "transcript": str(transcript_path),
        "spec": spec_serializable,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Auto-pick diverse sessions
# ---------------------------------------------------------------------------

DEFAULT_TRANSCRIPTS: list[tuple[str, str]] = [
    # Populate with paths to your own Claude Code transcript .jsonl files.
    # Format: ("<path_to_transcript.jsonl>", "<session_label>")
    # Example:
    #   ("~/.claude/projects/<project>/<session_id>.jsonl", "my_session"),
]


def main():
    parser = argparse.ArgumentParser(description="Convert Claude Code transcripts to ClawVM workloads")
    parser.add_argument("--transcript", type=Path, help="Path to a specific .jsonl transcript")
    parser.add_argument("--name", type=str, default="session", help="Session name for output")
    parser.add_argument("--auto", type=int, default=0, help="Auto-pick N diverse sessions")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--budget", type=int, default=300)
    parser.add_argument("--max-turns", type=int, default=40)
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d")
    out_dir = args.out_dir or (_REPLAY_DIR / "runs" / f"real_traces_{ts}")
    out_dir.mkdir(parents=True, exist_ok=True)

    transcripts = []
    if args.transcript:
        transcripts.append((args.transcript, args.name))
    elif args.auto > 0:
        transcripts = [(Path(p), n) for p, n in DEFAULT_TRANSCRIPTS[:args.auto]]
    else:
        transcripts = [(Path(p), n) for p, n in DEFAULT_TRANSCRIPTS]

    if not transcripts:
        print("No transcripts specified. Use --transcript <path> or populate DEFAULT_TRANSCRIPTS.")
        sys.exit(1)

    all_session_results = []

    print(f"{'='*70}")
    print(f"  Real Trace Conversion — {len(transcripts)} sessions")
    print(f"{'='*70}")

    for tpath, tname in transcripts:
        if not tpath.exists():
            print(f"  SKIP: {tpath} not found")
            continue
        session_result = process_transcript(tpath, tname, out_dir, args.budget, args.max_turns)
        all_session_results.append(session_result)

    # Print summary table
    print(f"\n  {'Session':<20} {'Policy':<25} {'Explicit':>9} {'Total':>7} {'Thrash':>8}")
    print(f"  {'-'*20} {'-'*25} {'-'*9} {'-'*7} {'-'*8}")
    for sr in all_session_results:
        for r in sr["results"]:
            exp = sum(r["faults_explicit"].values())
            print(f"  {r['session']:<20} {r['policy']:<25} {exp:>9} "
                  f"{r['total_faults']:>7} {r['thrash_index']:>8.4f}")

    # Save manifest
    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "out_dir": str(out_dir),
        "budget": args.budget,
        "max_turns": args.max_turns,
        "sessions": all_session_results,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str) + "\n"
    )
    print(f"\n  Output: {out_dir}")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    main()
