#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Convert Mem2ActBench task JSONL into normalized DecisionTrace replay events."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def _iso(ts_offset: int) -> str:
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    return (base + dt.timedelta(seconds=ts_offset)).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _hash_sig(name: str, args_json: str) -> str:
    return hashlib.sha256(f"{name}|{args_json}".encode("utf-8")).hexdigest()


def _event_id(trace_id: str, session_id: str, task_id: str, turn_index: int, event_type: str) -> str:
    material = f"{trace_id}|{session_id}|{task_id}|{turn_index}|{event_type}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def _pick(d: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in d and d[key] is not None:
            return d[key]
    return None


def _to_messages(task: Dict[str, Any]) -> List[Dict[str, Any]]:
    history = _pick(task, ["history", "messages", "context", "dialogue"])
    if isinstance(history, list):
        out = []
        for m in history:
            if isinstance(m, dict):
                role = str(_pick(m, ["role", "speaker", "from"]) or "user")
                content = str(_pick(m, ["content", "text", "message"]) or "")
                out.append({"role": role, "content": content})
            else:
                out.append({"role": "user", "content": str(m)})
        return out
    return []


def _expected_tool(task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tool = _pick(task, ["expected_tool_call", "expected_tool", "target_tool", "gold_tool_call"])
    if isinstance(tool, dict):
        name = str(_pick(tool, ["name", "tool", "tool_name"]) or "")
        args = _pick(tool, ["args", "arguments", "input"])
        if name:
            args_json = _canonical_json(args if args is not None else {})
            return {
                "name": name,
                "args": args if args is not None else {},
                "args_json": args_json,
                "signature_hash": _hash_sig(name, args_json),
            }
    return None


def build_trace(tasks: List[Dict[str, Any]], trace_id: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    ts_cursor = 0

    for idx, task in enumerate(tasks):
        task_id = str(_pick(task, ["task_id", "id", "uid"]) or f"task_{idx}")
        session_id = str(_pick(task, ["session_id", "sessionId"]) or f"mem2act_{task_id}")

        messages = _to_messages(task)
        expected = _expected_tool(task)

        events.append(
            {
                "trace_id": trace_id,
                "session_id": session_id,
                "event_id": _event_id(trace_id, session_id, task_id, 0, "before_model_call"),
                "event_type": "before_model_call",
                "ts": _iso(ts_cursor),
                "turn_index": 0,
                "selection": {
                    "candidates": [
                        {
                            "page_id": f"mem2act_ctx_{task_id}",
                            "page_type": "conversation_segment",
                            "min_repr": "structured",
                            "selected_repr": "structured",
                            "token_cost": max(len(_canonical_json(messages)) // 4, 1),
                            "utility": 1.0,
                            "dirty": False,
                            "provenance_ref": f"mem2act:{task_id}:history",
                        }
                    ],
                    "total_selected_tokens": max(len(_canonical_json(messages)) // 4, 1),
                    "invariant_pressure": False,
                },
                "raw": {
                    "source": "mem2act_adapter",
                    "task_id": task_id,
                    "task": task,
                },
            }
        )
        ts_cursor += 1

        if expected is not None:
            events.append(
                {
                    "trace_id": trace_id,
                    "session_id": session_id,
                    "event_id": _event_id(trace_id, session_id, task_id, 1, "after_tool_call"),
                    "event_type": "after_tool_call",
                    "ts": _iso(ts_cursor),
                    "turn_index": 1,
                    "tool": {
                        "name": expected["name"],
                        "args_canonical_json": expected["args_json"],
                        "signature_hash": expected["signature_hash"],
                        "artifact_ref": f"mem2act:{task_id}:expected_tool_output",
                        "latency_ms": 1,
                        "cache_hit": False,
                    },
                    "raw": {
                        "source": "mem2act_adapter",
                        "task_id": task_id,
                        "expected_tool": expected,
                    },
                }
            )
            ts_cursor += 1

    return events


def _write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")


def _write_json(path: Path, obj: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=True)
        fh.write("\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert Mem2ActBench JSONL into replay-trace skeleton files.")
    parser.add_argument("--input", required=True, help="Path to Mem2ActBench JSONL.")
    parser.add_argument("--out-prefix", required=True, help="Output prefix (without extension).")
    parser.add_argument("--trace-id", default="trace_mem2act_adapter", help="Trace id to embed in outputs.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    in_path = Path(args.input)
    out_prefix = Path(args.out_prefix)

    tasks = _read_jsonl(in_path)
    events = build_trace(tasks, trace_id=args.trace_id)

    out_events = out_prefix.with_suffix(".events.jsonl")
    out_manifest = out_prefix.with_suffix(".manifest.json")

    out_events.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.parent.mkdir(parents=True, exist_ok=True)

    _write_jsonl(out_events, events)
    _write_json(
        out_manifest,
        {
            "trace_id": args.trace_id,
            "source": str(in_path),
            "task_count": len(tasks),
            "event_count": len(events),
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "notes": [
                "Adapter generates skeleton replay traces from Mem2ActBench tasks.",
                "Expected tool calls are emitted when benchmark fields are present.",
                "Unknown benchmark schema fields are preserved in raw task payload.",
            ],
        },
    )

    print(f"mem2act: tasks={len(tasks)} events={len(events)}")
    print(f"mem2act: events={out_events}")
    print(f"mem2act: manifest={out_manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
