#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CLI to discover OpenClaw persisted state directories on the local machine."""
import argparse
import json
from pathlib import Path
from typing import List

from clawvm_replay.discovery import discover_openclaw_candidates, pick_best_candidate


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Discover likely OpenClaw state roots with sessions.json and transcript jsonl files.")
    parser.add_argument(
        "--search-root",
        action="append",
        default=[],
        help="Additional root to scan (repeatable). Defaults include common OpenClaw paths.",
    )
    parser.add_argument("--max-depth", type=int, default=6, help="Maximum scan depth per root.")
    parser.add_argument("--sample-limit", type=int, default=5, help="Max sample files to print per root.")
    parser.add_argument("--require-sessions", action="store_true", help="When selecting best candidate, require sessions.json.")
    parser.add_argument("--require-jsonl", action="store_true", help="When selecting best candidate, require jsonl transcripts.")
    parser.add_argument("--best-only", action="store_true", help="Print only the best root path.")
    parser.add_argument("--out", help="Optional JSON output path.")
    return parser.parse_args()


def _print_human(candidates: List[dict], best: dict) -> None:
    if not candidates:
        print("discover: no candidate roots found")
        return

    print(f"discover: candidates={len(candidates)}")
    for c in candidates:
        print(
            "discover: root={root} sessions={sessions} jsonl={jsonl} score={score}".format(
                root=c["root"],
                sessions=c["sessions_count"],
                jsonl=c["jsonl_count"],
                score=c["score"],
            )
        )

    if best is not None:
        print(f"discover: best={best['root']}")
    else:
        print("discover: best=<none>")


def main() -> int:
    args = parse_args()

    search_roots = [Path(p) for p in args.search_root] if args.search_root else None
    candidates = discover_openclaw_candidates(
        search_roots=search_roots,
        max_depth=max(args.max_depth, 1),
        sample_limit=max(args.sample_limit, 1),
    )

    best = pick_best_candidate(
        candidates,
        require_sessions=args.require_sessions,
        require_jsonl=args.require_jsonl,
    )

    payload = {
        "candidates": candidates,
        "best": best,
        "selection_policy": {
            "require_sessions": args.require_sessions,
            "require_jsonl": args.require_jsonl,
        },
    }

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        print(f"discover: json={out}")

    if args.best_only:
        if best is None:
            return 1
        print(best["root"])
        return 0

    _print_human(candidates, best)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
