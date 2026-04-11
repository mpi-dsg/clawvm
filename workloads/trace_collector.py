#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Collect ClawVM traces from a completed session and run replay analysis.

Reads the ClawVM hook trace (.trace.jsonl), snapshot (.snapshot.json),
and the Claude Code transcript (.jsonl) to produce a normalized event
stream suitable for the replay pipeline.

Usage:
    python3 trace_collector.py <project_dir> [session_id]

Outputs:
    runs/<timestamp>/
        trace.events.jsonl     — normalized DecisionTrace events
        trace.manifest.json    — ingestion manifest
        trace.metrics.json     — replay metrics
        snapshot.json          — ClawVM engine snapshot
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

# Add parent paths for imports.
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

_REPLAY_DIR = _ROOT_DIR / "replay_py"
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

from clawvm_replay.replay import compute_metrics, read_jsonl


def _find_clawvm_traces(project_dir: Path) -> list[Path]:
    clawvm_dir = project_dir / ".claude" / "clawvm"
    if not clawvm_dir.exists():
        return []
    return sorted(clawvm_dir.glob("*.trace.jsonl"))


def _find_transcript(project_dir: Path, session_id: str) -> Path | None:
    """Find the Claude Code transcript for a session."""
    # Claude Code stores transcripts under ~/.claude/projects/<encoded-path>/
    claude_dir = Path.home() / ".claude" / "projects"
    if not claude_dir.exists():
        return None

    # Try to find by session ID in transcript files.
    for proj_dir in claude_dir.iterdir():
        if not proj_dir.is_dir():
            continue
        for jsonl in proj_dir.glob("*.jsonl"):
            if session_id in jsonl.name:
                return jsonl
    return None


def collect(project_dir: Path, session_id: str | None = None) -> Path:
    clawvm_dir = project_dir / ".claude" / "clawvm"
    if not clawvm_dir.exists():
        print(f"Error: No ClawVM state at {clawvm_dir}", file=sys.stderr)
        sys.exit(1)

    # Find traces.
    traces = _find_clawvm_traces(project_dir)
    if not traces:
        print("Error: No ClawVM traces found.", file=sys.stderr)
        sys.exit(1)

    if session_id:
        traces = [t for t in traces if session_id in t.name]
        if not traces:
            print(f"Error: No trace for session {session_id}", file=sys.stderr)
            sys.exit(1)

    # Create output directory.
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = _ROOT_DIR / "replay_py" / "runs" / f"live_{ts}"
    out_dir.mkdir(parents=True, exist_ok=True)

    all_events = []
    for trace_path in traces:
        sid = trace_path.stem.replace(".trace", "")
        events = read_jsonl(trace_path)
        all_events.extend(events)

        # Copy snapshot if present.
        snap = clawvm_dir / f"{sid}.snapshot.json"
        if snap.exists():
            shutil.copy2(snap, out_dir / f"{sid}.snapshot.json")

        # Copy state file if present.
        state = clawvm_dir / f"{sid}.state.json"
        if state.exists():
            shutil.copy2(state, out_dir / f"{sid}.state.json")

    # Write collected events.
    events_path = out_dir / "trace.events.jsonl"
    with events_path.open("w", encoding="utf-8") as fh:
        for ev in all_events:
            fh.write(json.dumps(ev, ensure_ascii=True) + "\n")

    # Compute metrics.
    metrics = compute_metrics(all_events)

    manifest = {
        "project_dir": str(project_dir),
        "session_id": session_id,
        "trace_files": [str(t) for t in traces],
        "event_count": len(all_events),
        "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }

    (out_dir / "trace.manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "trace.metrics.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )

    print(f"Collected {len(all_events)} events from {len(traces)} trace(s)")
    print(f"Output: {out_dir}")
    print(f"Metrics: total_faults={metrics.get('total_faults', 0)}, "
          f"thrash={metrics.get('thrash_index', 0):.4f}")

    return out_dir


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python3 trace_collector.py <project_dir> [session_id]", file=sys.stderr)
        sys.exit(1)

    project_dir = Path(sys.argv[1])
    session_id = sys.argv[2] if len(sys.argv) > 2 else None
    collect(project_dir, session_id)


if __name__ == "__main__":
    main()
