#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ingest OpenClaw persisted traces into normalized DecisionTrace JSONL."""
import argparse
from pathlib import Path

from clawvm_replay.discovery import discover_openclaw_candidates, pick_best_candidate
from clawvm_replay.normalize import normalize_openclaw_events, write_json, write_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest OpenClaw persisted traces into normalized DecisionTrace JSONL.")
    parser.add_argument("--openclaw-root", help="Root directory containing OpenClaw json/jsonl state files.")
    parser.add_argument("--auto-discover", action="store_true", help="Auto-discover OpenClaw state root from common paths.")
    parser.add_argument(
        "--search-root",
        action="append",
        default=[],
        help="Additional discovery root (repeatable). Used with --auto-discover.",
    )
    parser.add_argument("--max-discovery-depth", type=int, default=6, help="Maximum depth per discovery root.")
    parser.add_argument("--trace-id", required=True, help="Stable trace identifier for the normalized output.")
    parser.add_argument("--out-events", required=True, help="Output DecisionTrace JSONL path.")
    parser.add_argument("--out-manifest", required=True, help="Output manifest JSON path.")
    return parser.parse_args()


def _resolve_root(args: argparse.Namespace) -> Path:
    if args.openclaw_root:
        return Path(args.openclaw_root).expanduser().resolve()

    if not args.auto_discover:
        raise SystemExit("ingest: provide --openclaw-root or enable --auto-discover")

    search_roots = [Path(p) for p in args.search_root] if args.search_root else None
    candidates = discover_openclaw_candidates(
        search_roots=search_roots,
        max_depth=max(args.max_discovery_depth, 1),
    )
    best = pick_best_candidate(candidates, require_sessions=True, require_jsonl=True)
    if best is None:
        raise SystemExit("ingest: auto-discover found no root with both sessions.json and jsonl transcripts")

    root = Path(str(best["root"])).resolve()
    print(f"ingest: auto-discovered root={root}")
    return root


def main() -> int:
    args = parse_args()
    root = _resolve_root(args)
    out_events = Path(args.out_events)
    out_manifest = Path(args.out_manifest)

    events, manifest = normalize_openclaw_events(root, trace_id=args.trace_id)

    out_events.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.parent.mkdir(parents=True, exist_ok=True)

    write_jsonl(out_events, events)
    write_json(out_manifest, manifest)

    print(f"ingest: wrote {manifest['event_count']} events across {manifest['session_count']} sessions")
    print(f"ingest: skipped malformed/empty lines={manifest['skipped_lines']}")
    print(f"ingest: events={out_events}")
    print(f"ingest: manifest={out_manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
