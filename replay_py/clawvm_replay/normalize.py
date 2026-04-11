# SPDX-License-Identifier: MIT
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _iso_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _iso_zero() -> str:
    return "1970-01-01T00:00:00+00:00"


def _parse_json_line(line: str) -> Optional[Dict[str, Any]]:
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _pick(d: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in d and d[key] is not None:
            return d[key]
    return None


def _to_iso(ts: Any) -> str:
    if ts is None:
        return _iso_zero()
    if isinstance(ts, (int, float)):
        try:
            return dt.datetime.fromtimestamp(float(ts), tz=dt.timezone.utc).isoformat()
        except Exception:
            return _iso_zero()
    if isinstance(ts, str):
        s = ts.strip()
        if not s:
            return _iso_zero()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            return dt.datetime.fromisoformat(s).astimezone(dt.timezone.utc).isoformat()
        except Exception:
            return _iso_zero()
    return _iso_zero()


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except TypeError:
        return json.dumps(str(value), ensure_ascii=True)


def _tool_signature(name: str, args_json: str) -> str:
    payload = f"{name}|{args_json}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _stable_event_id(
    trace_id: str,
    session_id: str,
    file_path: Path,
    line_no: int,
    turn_idx: int,
    event_type: str,
) -> str:
    material = f"{trace_id}|{session_id}|{file_path}|{line_no}|{turn_idx}|{event_type}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _iter_session_entries(data: Any) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []

    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                entries.append(item)
        return entries

    if not isinstance(data, dict):
        return entries

    if isinstance(data.get("id"), str):
        entries.append(data)
        return entries

    container = _pick(data, ["sessions", "session_map", "sessionMap", "data"])
    if isinstance(container, list):
        for item in container:
            if isinstance(item, dict):
                entries.append(item)
        return entries

    if isinstance(container, dict):
        for sid, item in container.items():
            if isinstance(item, dict):
                out = dict(item)
                out.setdefault("id", str(sid))
                entries.append(out)
        return entries

    for sid, item in data.items():
        if isinstance(item, dict):
            out = dict(item)
            out.setdefault("id", str(sid))
            entries.append(out)

    return entries


def _load_sessions_metadata(root: Path) -> Tuple[Dict[str, Dict[str, Any]], List[str], int]:
    session_files = sorted(root.rglob("sessions.json"))
    metadata: Dict[str, Dict[str, Any]] = {}
    parse_errors = 0

    for path in session_files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            parse_errors += 1
            continue

        for entry in _iter_session_entries(payload):
            sid = _pick(entry, ["id", "session_id", "sessionId"])
            if not isinstance(sid, str) or not sid.strip():
                continue
            sid = sid.strip()

            meta = {
                "source_file": str(path),
            }
            for key in [
                "createdAt",
                "created_at",
                "updatedAt",
                "updated_at",
                "lastFlushAt",
                "last_flush_at",
                "tokenCount",
                "token_count",
                "totalTokens",
                "total_tokens",
            ]:
                if key in entry:
                    meta[key] = entry[key]

            if sid not in metadata:
                metadata[sid] = meta
            else:
                merged = dict(metadata[sid])
                merged.update(meta)
                metadata[sid] = merged

    return metadata, [str(p) for p in session_files], parse_errors


def _extract_session_id(obj: Dict[str, Any], fallback: str) -> str:
    sid = _pick(
        obj,
        [
            "session_id",
            "sessionId",
            "session",
            "conversation_id",
            "conversationId",
        ],
    )
    if isinstance(sid, dict):
        sid = _pick(sid, ["id", "session_id", "sessionId"])
    if isinstance(sid, str) and sid.strip():
        return sid.strip()
    return fallback


def _extract_turn_index(obj: Dict[str, Any], fallback: int) -> int:
    raw = _pick(obj, ["turn_index", "turnIndex", "turn", "index", "idx"])
    try:
        if raw is not None:
            return max(int(raw), 0)
    except Exception:
        pass
    return fallback


def _extract_timestamp(obj: Dict[str, Any]) -> str:
    return _to_iso(_pick(obj, ["ts", "timestamp", "time", "created_at", "createdAt", "date"]))


def _looks_like_compaction(obj: Dict[str, Any]) -> bool:
    probe = _canonical_json(obj).lower()
    return "compaction" in probe or "compact" in probe


def _looks_like_reset(obj: Dict[str, Any]) -> bool:
    probe = _canonical_json(obj).lower()
    return any(token in probe for token in ["/new", "/reset", "reset_session", "new_session"])


def _looks_like_recall(obj: Dict[str, Any]) -> bool:
    probe = _canonical_json(obj).lower()
    return any(token in probe for token in ["memorysearch", "memory_search", "recall", "retrieve", "search"])


def _extract_tool(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tool_obj = obj.get("tool")
    name = None
    args = None
    latency_ms = None
    cache_hit = None

    if isinstance(tool_obj, dict):
        name = _pick(tool_obj, ["name", "tool", "tool_name"])
        args = _pick(tool_obj, ["args", "arguments", "input"])
        latency_ms = _pick(tool_obj, ["latency_ms", "latencyMs", "duration_ms", "durationMs"])
        cache_hit = _pick(tool_obj, ["cache_hit", "cacheHit"])

    if name is None:
        name = _pick(obj, ["tool_name", "toolName", "name"])
    if args is None:
        args = _pick(obj, ["tool_args", "toolArgs", "args", "arguments", "input"])
    if latency_ms is None:
        latency_ms = _pick(obj, ["latency_ms", "latencyMs", "duration_ms", "durationMs"])
    if cache_hit is None:
        cache_hit = _pick(obj, ["cache_hit", "cacheHit"])

    if not isinstance(name, str) or not name.strip():
        return None

    args_json = _canonical_json(args if args is not None else {})
    info = {
        "name": name.strip(),
        "args_canonical_json": args_json,
        "signature_hash": _tool_signature(name.strip(), args_json),
    }

    artifact_ref = _pick(obj, ["artifact_ref", "artifactRef", "output_ref", "outputRef", "result_ref", "resultRef"])
    if isinstance(artifact_ref, str):
        info["artifact_ref"] = artifact_ref

    try:
        if latency_ms is not None:
            info["latency_ms"] = max(int(latency_ms), 0)
    except Exception:
        pass

    if isinstance(cache_hit, bool):
        info["cache_hit"] = cache_hit

    return info


def _infer_event_type(obj: Dict[str, Any], has_tool: bool) -> str:
    raw_type = _pick(obj, ["event_type", "eventType", "type", "kind", "stage"])
    if isinstance(raw_type, str):
        t = raw_type.lower()
        if "before" in t and "model" in t:
            return "before_model_call"
        if "after" in t and "model" in t:
            return "after_model_call"
        if "tool" in t:
            return "after_tool_call"
        if "pre" in t and "flush" in t:
            return "pre_compaction_flush"
        if "compaction" in t and ("final" in t or "done" in t):
            return "compaction_finalize"
        if "reset" in t or "new" in t:
            return "before_reset"
        if "recall" in t or "search" in t or "retrieve" in t:
            return "recall_attempt"
        if "fault" in t:
            return "fault"

    if _looks_like_reset(obj):
        return "before_reset"
    if _looks_like_compaction(obj):
        probe = _canonical_json(obj).lower()
        if "flush" in probe:
            return "pre_compaction_flush"
        return "compaction_finalize"
    if has_tool:
        return "after_tool_call"
    if _looks_like_recall(obj):
        return "recall_attempt"

    return "after_model_call"


def _extract_recall(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    recall = obj.get("recall") if isinstance(obj.get("recall"), dict) else {}
    backend = _pick(recall, ["backend", "provider"])
    query = _pick(recall, ["query", "q"])
    outcome = _pick(recall, ["outcome", "status", "result"])
    reason = _pick(recall, ["reason_code", "reasonCode", "reason", "error_code", "errorCode"])
    count = _pick(recall, ["results_count", "resultsCount", "count", "hits"])

    if backend is None:
        backend = _pick(obj, ["backend", "provider"])
    if query is None:
        query = _pick(obj, ["query", "q"])
    if outcome is None:
        outcome = _pick(obj, ["outcome", "status", "result"])
    if reason is None:
        reason = _pick(obj, ["reason_code", "reasonCode", "reason", "error_code", "errorCode"])
    if count is None:
        count = _pick(obj, ["results_count", "resultsCount", "count", "hits"])

    if backend is None and query is None and outcome is None and reason is None and count is None:
        return None

    norm = {}
    if isinstance(backend, str):
        norm["backend"] = backend
    if isinstance(query, str):
        norm["query"] = query

    out = str(outcome).lower() if outcome is not None else ""
    if out in {"match", "hit", "ok", "success"}:
        norm["outcome"] = "match"
    elif out in {"no_match", "none", "empty", "not_found"}:
        norm["outcome"] = "no_match"
    elif "deny" in out:
        norm["outcome"] = "denied"
    elif "error" in out or "fail" in out:
        norm["outcome"] = "backend_error"

    if isinstance(reason, str) and reason:
        norm["reason_code"] = reason

    try:
        if count is not None:
            norm["results_count"] = max(int(count), 0)
    except Exception:
        pass

    return norm if norm else None


def normalize_openclaw_events(
    openclaw_root: Path,
    trace_id: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    root = Path(openclaw_root)
    jsonl_files = sorted(root.rglob("*.jsonl"))
    session_metadata, session_files, sessions_parse_errors = _load_sessions_metadata(root)

    events: List[Dict[str, Any]] = []
    per_session_turn: Dict[str, int] = {}
    skipped_lines = 0

    for path in jsonl_files:
        fallback_session = path.stem
        with path.open("r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                obj = _parse_json_line(line)
                if obj is None:
                    skipped_lines += 1
                    continue

                session_id = _extract_session_id(obj, fallback=fallback_session)
                turn_idx = _extract_turn_index(obj, fallback=per_session_turn.get(session_id, 0))
                per_session_turn[session_id] = turn_idx + 1

                tool_info = _extract_tool(obj)
                event_type = _infer_event_type(obj, has_tool=tool_info is not None)

                out: Dict[str, Any] = {
                    "trace_id": trace_id,
                    "session_id": session_id,
                    "event_id": _stable_event_id(
                        trace_id=trace_id,
                        session_id=session_id,
                        file_path=path,
                        line_no=lineno,
                        turn_idx=turn_idx,
                        event_type=event_type,
                    ),
                    "event_type": event_type,
                    "ts": _extract_timestamp(obj),
                    "turn_index": turn_idx,
                    "raw": {
                        "file": str(path),
                        "line": lineno,
                        "record": obj,
                    },
                }

                if session_id in session_metadata:
                    out["session_metadata"] = session_metadata[session_id]

                if tool_info is not None:
                    out["tool"] = tool_info

                recall = _extract_recall(obj)
                if recall is not None:
                    out["recall"] = recall

                if event_type == "fault":
                    out["fault"] = {
                        "fault_type": "refetch_fault",
                        "detail": "source tagged as fault without normalized subtype",
                    }

                events.append(out)

    manifest = {
        "trace_id": trace_id,
        "source_root": str(root),
        "source_jsonl_files": [str(p) for p in jsonl_files],
        "source_sessions_files": session_files,
        "event_count": len(events),
        "session_count": len({e["session_id"] for e in events}),
        "session_metadata_count": len(session_metadata),
        "sessions_parse_errors": sessions_parse_errors,
        "skipped_lines": skipped_lines,
        "created_at": _iso_now(),
    }

    events.sort(key=lambda e: (e.get("ts", _iso_zero()), e["session_id"], e.get("turn_index", 0), e["event_id"]))
    return events, manifest


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")


def write_json(path: Path, obj: Dict[str, Any]) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=True)
        fh.write("\n")
