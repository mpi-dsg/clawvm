# SPDX-License-Identifier: MIT
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def write_json(path: Path, obj: Dict[str, Any]) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=True)
        fh.write("\n")


def _init_fault_counts() -> Dict[str, int]:
    return {
        "refetch_fault": 0,
        "duplicate_tool_fault": 0,
        "pinned_invariant_miss": 0,
        "post_compaction_bootstrap_fault": 0,
        "silent_recall_fault": 0,
        "flush_miss_fault": 0,
    }


def compute_metrics(events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    fault_counts = _init_fault_counts()
    sessions = set()
    before_model_calls = 0

    seen_tool_signatures = {}
    dirty_state = {}

    heuristic_duplicate_tool_faults = 0
    heuristic_flush_miss_faults = 0
    writeback_rejected_total = 0
    writeback_rejected_by_reason: Dict[str, int] = {}

    event_count = 0
    for ev in events:
        event_count += 1
        sid = str(ev.get("session_id", ""))
        sessions.add(sid)
        et = ev.get("event_type", "")

        if et == "before_model_call":
            before_model_calls += 1

        # Explicit fault events from normalized traces.
        fault = ev.get("fault")
        if isinstance(fault, dict):
            ftype = fault.get("fault_type")
            if isinstance(ftype, str) and ftype in fault_counts:
                fault_counts[ftype] += 1

        # Heuristic duplicate-tool fault from repeated equivalent calls.
        tool = ev.get("tool")
        if isinstance(tool, dict):
            sig = tool.get("signature_hash")
            cache_hit = tool.get("cache_hit")
            if isinstance(sig, str) and sig:
                seen = seen_tool_signatures.setdefault(sid, set())
                if sig in seen and cache_hit is not True:
                    heuristic_duplicate_tool_faults += 1
                seen.add(sig)

        # Dirty-state tracking from selection metadata.
        selection = ev.get("selection")
        if isinstance(selection, dict):
            candidates = selection.get("candidates")
            if isinstance(candidates, list):
                if any(isinstance(c, dict) and c.get("dirty") is True for c in candidates):
                    dirty_state[sid] = True

        # Writeback commit clears dirty state.
        # Accept both schema key names: "status" (runtime) and
        # "validation_status" (legacy/normalized).
        writeback = ev.get("writeback")
        if isinstance(writeback, dict):
            status = writeback.get("status") or writeback.get("validation_status")
            reason = writeback.get("reason_code")
            if status == "committed":
                dirty_state[sid] = False
            if status == "rejected":
                writeback_rejected_total += 1
                reason_key = str(reason) if reason is not None else "UNKNOWN"
                writeback_rejected_by_reason[reason_key] = writeback_rejected_by_reason.get(reason_key, 0) + 1
        elif ev.get("event_type") == "writeback_rejected":
            # Support logs that signal rejection via event_type without nested writeback object.
            reason = None
            if isinstance(ev.get("raw"), dict):
                reason = ev["raw"].get("reason_code")
            reason_key = str(reason) if reason is not None else "UNKNOWN"
            writeback_rejected_total += 1
            writeback_rejected_by_reason[reason_key] = writeback_rejected_by_reason.get(reason_key, 0) + 1

        # Heuristic flush miss at boundaries with dirty pages.
        if et in {"before_reset", "compaction_finalize", "pre_compaction_flush"}:
            if dirty_state.get(sid) is True:
                heuristic_flush_miss_faults += 1

        # Heuristic silent recall fault.
        recall = ev.get("recall")
        if isinstance(recall, dict):
            outcome = recall.get("outcome")
            reason = recall.get("reason_code")
            count = recall.get("results_count", 0)
            try:
                count = int(count)
            except Exception:
                count = 0
            if count == 0 and outcome in {"denied", "backend_error"}:
                fault_counts["silent_recall_fault"] += 1
            elif count == 0 and reason:
                fault_counts["silent_recall_fault"] += 1

    total_faults_explicit = sum(fault_counts.values())

    # Policy-controllable faults exclude silent-recall (backend denials are
    # workload-inherent and outside policy control — see paper Section 3).
    policy_controllable_faults = total_faults_explicit - fault_counts["silent_recall_fault"]

    total_faults = total_faults_explicit + heuristic_duplicate_tool_faults + heuristic_flush_miss_faults

    # Conservative proxy: model-call opportunities minus strict invariant failures.
    hits_proxy = max(
        before_model_calls
        - fault_counts["pinned_invariant_miss"]
        - fault_counts["post_compaction_bootstrap_fault"],
        0,
    )

    thrash_index = float(total_faults) / float(hits_proxy + 1)

    return {
        "event_count": event_count,
        "session_count": len([s for s in sessions if s]),
        "before_model_call_count": before_model_calls,
        "faults_explicit": fault_counts,
        "policy_controllable_faults": policy_controllable_faults,
        "faults_heuristic": {
            "duplicate_tool_fault": heuristic_duplicate_tool_faults,
            "flush_miss_fault": heuristic_flush_miss_faults,
        },
        "writeback_rejected_total": writeback_rejected_total,
        "writeback_rejected_by_reason": writeback_rejected_by_reason,
        "total_faults": total_faults,
        "hits_proxy": hits_proxy,
        "thrash_index": thrash_index,
        "notes": [
            "policy_controllable_faults excludes silent_recall_fault (backend denials are workload-inherent).",
            "Heuristic duplicate-tool faults are repeated equivalent tool signatures without cache hits.",
            "Heuristic flush-miss faults are lifecycle boundaries with dirty pages and no observed commit.",
            "Proxy hit count is conservative and intended for deterministic trend comparison.",
        ],
    }
