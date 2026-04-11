# SPDX-License-Identifier: MIT
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


def _iso(offset_seconds: int) -> str:
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    return (base + dt.timedelta(seconds=offset_seconds)).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sig(name: str, args: Dict[str, Any]) -> str:
    args_json = _canonical_json(args)
    return hashlib.sha256(f"{name}|{args_json}".encode("utf-8")).hexdigest()


def _event_id(trace_id: str, session_id: str, seq: int, event_type: str) -> str:
    material = f"{trace_id}|{session_id}|{seq}|{event_type}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _event(
    trace_id: str,
    session_id: str,
    seq: int,
    event_type: str,
    turn_index: int,
    ts_offset: int,
    extra: Dict[str, Any] = None,
) -> Dict[str, Any]:
    out = {
        "trace_id": trace_id,
        "session_id": session_id,
        "event_id": _event_id(trace_id, session_id, seq, event_type),
        "event_type": event_type,
        "ts": _iso(ts_offset),
        "turn_index": turn_index,
    }
    if extra:
        out.update(extra)
    return out


def _assert(path: str, op: str, value: Any, description: str) -> Dict[str, Any]:
    return {
        "path": path,
        "op": op,
        "value": value,
        "description": description,
    }


def scenario_post_compaction_bootstrap(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_post_compaction_bootstrap"
    session_id = "tier1_bootstrap"

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="before_model_call",
            turn_index=0,
            ts_offset=0,
            extra={
                "selection": {
                    "candidates": [
                        {
                            "page_id": "bootstrap_policy_main",
                            "page_type": "bootstrap_policy",
                            "min_repr": "structured",
                            "selected_repr": "structured",
                            "token_cost": 64,
                            "utility": 5.0,
                            "dirty": False,
                            "provenance_ref": "workspace:AGENTS.md",
                        }
                    ],
                    "total_selected_tokens": 64,
                    "invariant_pressure": False,
                }
            },
        ),
        _event(trace_id, session_id, seq=2, event_type="compaction_finalize", turn_index=1, ts_offset=1),
        _event(
            trace_id,
            session_id,
            seq=3,
            event_type="fault",
            turn_index=2,
            ts_offset=2,
            extra={
                "fault": {
                    "fault_type": "post_compaction_bootstrap_fault",
                    "page_id": "bootstrap_policy_main",
                    "detail": "bootstrap policy not re-established after compaction",
                }
            },
        ),
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert(
                "faults_explicit.post_compaction_bootstrap_fault",
                ">=",
                1,
                "post-compaction bootstrap faults must be observable",
            ),
            _assert("total_faults", ">=", 1, "trace must contain at least one fault"),
        ],
    }
    return trace_id, events, assertions


def scenario_reset_dirty_flush_miss(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_reset_dirty_flush_miss"
    session_id = "tier1_reset_flush"

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="before_model_call",
            turn_index=0,
            ts_offset=0,
            extra={
                "selection": {
                    "candidates": [
                        {
                            "page_id": "plan_active",
                            "page_type": "plan",
                            "min_repr": "structured",
                            "selected_repr": "structured",
                            "token_cost": 40,
                            "utility": 3.0,
                            "dirty": True,
                            "provenance_ref": "session:turn0",
                        }
                    ],
                    "total_selected_tokens": 40,
                    "invariant_pressure": False,
                }
            },
        ),
        _event(trace_id, session_id, seq=2, event_type="before_reset", turn_index=1, ts_offset=1),
        _event(
            trace_id,
            session_id,
            seq=3,
            event_type="fault",
            turn_index=1,
            ts_offset=2,
            extra={
                "fault": {
                    "fault_type": "flush_miss_fault",
                    "page_id": "plan_active",
                    "detail": "dirty state reset without commit",
                }
            },
        ),
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert("faults_explicit.flush_miss_fault", ">=", 1, "flush miss must be explicit at reset boundary"),
        ],
    }
    return trace_id, events, assertions


def scenario_threshold_jump_race(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_threshold_jump_race"
    session_id = "tier1_threshold"

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="before_model_call",
            turn_index=0,
            ts_offset=0,
            extra={
                "budget": {
                    "context_window_tokens": 200000,
                    "output_budget_tokens": 4000,
                    "fixed_overhead_tokens": 8000,
                    "reserve_floor_tokens": 24000,
                    "available_budget_tokens": 164000,
                },
                "selection": {
                    "candidates": [
                        {
                            "page_id": "decision_1",
                            "page_type": "plan",
                            "min_repr": "structured",
                            "selected_repr": "structured",
                            "token_cost": 120,
                            "utility": 2.0,
                            "dirty": True,
                            "provenance_ref": "session:threshold_jump",
                        }
                    ],
                    "total_selected_tokens": 120,
                    "invariant_pressure": False,
                },
            },
        ),
        _event(trace_id, session_id, seq=2, event_type="compaction_finalize", turn_index=1, ts_offset=1),
        _event(
            trace_id,
            session_id,
            seq=3,
            event_type="fault",
            turn_index=1,
            ts_offset=2,
            extra={
                "fault": {
                    "fault_type": "flush_miss_fault",
                    "page_id": "decision_1",
                    "detail": "threshold jump skipped pre-compaction durability commit",
                }
            },
        ),
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert("faults_explicit.flush_miss_fault", ">=", 1, "threshold jump should surface a flush miss in this regression trace"),
        ],
    }
    return trace_id, events, assertions


def scenario_silent_recall_visibility(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_silent_recall_visibility"
    session_id = "tier1_recall"

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="recall_attempt",
            turn_index=0,
            ts_offset=0,
            extra={
                "recall": {
                    "backend": "memory_search",
                    "query": "user billing preference",
                    "outcome": "denied",
                    "reason_code": "SCOPE_DENIED",
                    "results_count": 0,
                }
            },
        )
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert("faults_explicit.silent_recall_fault", ">=", 1, "deny/error recall empties must be visible as silent recall faults"),
        ],
    }
    return trace_id, events, assertions


def scenario_unsafe_persistence_rejection(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_unsafe_persistence_rejection"
    session_id = "tier1_writeback"

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="writeback_staged",
            turn_index=0,
            ts_offset=0,
            extra={
                "writeback": {
                    "journal_id": "j1",
                    "field": "memory/MEMORY.md",
                    "op": "merge",
                    "scope": "project",
                    "evidence_ref": "session:turn0",
                    "validation_status": "staged",
                    "reason_code": "NONE",
                }
            },
        ),
        _event(
            trace_id,
            session_id,
            seq=2,
            event_type="writeback_rejected",
            turn_index=0,
            ts_offset=1,
            extra={
                "writeback": {
                    "journal_id": "j1",
                    "field": "memory/MEMORY.md",
                    "op": "merge",
                    "scope": "project",
                    "evidence_ref": "session:turn0",
                    "validation_status": "rejected",
                    "reason_code": "DESTRUCTIVE_OP",
                }
            },
        ),
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert("writeback_rejected_total", ">=", 1, "unsafe writeback attempts must be rejected"),
            _assert(
                "writeback_rejected_by_reason.DESTRUCTIVE_OP",
                ">=",
                1,
                "destructive operations must receive DESTRUCTIVE_OP reason code",
            ),
        ],
    }
    return trace_id, events, assertions


def scenario_evidence_churn_duplicate_tool(trace_prefix: str) -> Tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    trace_id = f"{trace_prefix}_evidence_churn_duplicate_tool"
    session_id = "tier1_evidence"
    tool_name = "web_fetch"
    args = {"url": "https://example.com/spec.pdf"}
    args_json = _canonical_json(args)
    sig = _sig(tool_name, args)

    events = [
        _event(
            trace_id,
            session_id,
            seq=1,
            event_type="after_tool_call",
            turn_index=0,
            ts_offset=0,
            extra={
                "tool": {
                    "name": tool_name,
                    "args_canonical_json": args_json,
                    "signature_hash": sig,
                    "artifact_ref": "artifact://spec/1",
                    "latency_ms": 200,
                    "cache_hit": False,
                }
            },
        ),
        _event(trace_id, session_id, seq=2, event_type="compaction_finalize", turn_index=1, ts_offset=1),
        _event(
            trace_id,
            session_id,
            seq=3,
            event_type="after_tool_call",
            turn_index=2,
            ts_offset=2,
            extra={
                "tool": {
                    "name": tool_name,
                    "args_canonical_json": args_json,
                    "signature_hash": sig,
                    "artifact_ref": "artifact://spec/1",
                    "latency_ms": 210,
                    "cache_hit": False,
                }
            },
        ),
    ]

    assertions = {
        "trace_id": trace_id,
        "checks": [
            _assert("faults_heuristic.duplicate_tool_fault", ">=", 1, "duplicate tool executions must be detected"),
        ],
    }
    return trace_id, events, assertions


SCENARIOS = {
    "post_compaction_bootstrap": scenario_post_compaction_bootstrap,
    "reset_dirty_flush_miss": scenario_reset_dirty_flush_miss,
    "threshold_jump_race": scenario_threshold_jump_race,
    "silent_recall_visibility": scenario_silent_recall_visibility,
    "unsafe_persistence_rejection": scenario_unsafe_persistence_rejection,
    "evidence_churn_duplicate_tool": scenario_evidence_churn_duplicate_tool,
}


def generate_selected_scenarios(trace_prefix: str, names: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    out = {}
    for name in names:
        fn = SCENARIOS[name]
        trace_id, events, assertions = fn(trace_prefix)
        out[name] = {
            "trace_id": trace_id,
            "events": events,
            "assertions": assertions,
        }
    return out


def write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")
