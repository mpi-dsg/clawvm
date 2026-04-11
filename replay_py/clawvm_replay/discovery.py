# SPDX-License-Identifier: MIT
import os
from pathlib import Path
from typing import Dict, Iterable, List, Optional


DEFAULT_SEARCH_ROOTS = [
    Path("~/.openclaw").expanduser(),
    Path("~/.config/openclaw").expanduser(),
    Path("~/Library/Application Support/OpenClaw").expanduser(),
    Path("~/Library/Application Support/Codex").expanduser(),
    Path("~/openclaw").expanduser(),
]


def _scan_root(root: Path, max_depth: int, sample_limit: int) -> Dict[str, object]:
    sessions_count = 0
    jsonl_count = 0
    sessions_samples: List[str] = []
    jsonl_samples: List[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        path_obj = Path(dirpath)
        rel_parts = path_obj.relative_to(root).parts if path_obj != root else ()
        depth = len(rel_parts)
        if depth >= max_depth:
            dirnames[:] = []

        if "sessions.json" in filenames:
            sessions_count += 1
            if len(sessions_samples) < sample_limit:
                sessions_samples.append(str(path_obj / "sessions.json"))

        for name in filenames:
            if name.endswith(".jsonl"):
                jsonl_count += 1
                if len(jsonl_samples) < sample_limit:
                    jsonl_samples.append(str(path_obj / name))

    score = sessions_count * 1000 + jsonl_count
    return {
        "root": str(root),
        "sessions_count": sessions_count,
        "jsonl_count": jsonl_count,
        "score": score,
        "sessions_samples": sessions_samples,
        "jsonl_samples": jsonl_samples,
    }


def discover_openclaw_candidates(
    search_roots: Optional[Iterable[Path]] = None,
    max_depth: int = 6,
    sample_limit: int = 5,
) -> List[Dict[str, object]]:
    roots = list(search_roots) if search_roots is not None else list(DEFAULT_SEARCH_ROOTS)

    seen = set()
    normalized_roots: List[Path] = []
    for r in roots:
        p = Path(r).expanduser().resolve()
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        normalized_roots.append(p)

    out: List[Dict[str, object]] = []
    for root in normalized_roots:
        if not root.exists() or not root.is_dir():
            continue
        summary = _scan_root(root, max_depth=max_depth, sample_limit=sample_limit)
        out.append(summary)

    out.sort(key=lambda x: (int(x.get("score", 0)), int(x.get("sessions_count", 0)), int(x.get("jsonl_count", 0))), reverse=True)
    return out


def pick_best_candidate(
    candidates: List[Dict[str, object]],
    require_sessions: bool = True,
    require_jsonl: bool = True,
) -> Optional[Dict[str, object]]:
    for c in candidates:
        sessions_ok = int(c.get("sessions_count", 0)) > 0 if require_sessions else True
        jsonl_ok = int(c.get("jsonl_count", 0)) > 0 if require_jsonl else True
        if sessions_ok and jsonl_ok:
            return c
    return None
