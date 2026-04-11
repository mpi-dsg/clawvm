# SPDX-License-Identifier: MIT
"""DecisionTrace — JSONL event logger for audit and replay.

Logs selection decisions, faults, writeback events, and lifecycle transitions
in the DecisionTrace schema for deterministic replay and regression testing.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .fault_observer import FaultEvent
from .writeback import WritebackEntry


def _iso_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


class DecisionTrace:
    """Append-only JSONL logger for ClawVM decisions and faults."""

    def __init__(
        self,
        trace_id: str,
        session_id: str,
        log_path: Optional[Path] = None,
    ) -> None:
        self.trace_id = trace_id
        self.session_id = session_id
        self.log_path = Path(log_path) if log_path else None
        self._events: List[Dict[str, Any]] = []
        self._event_counter: int = 0

        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _next_id(self) -> str:
        self._event_counter += 1
        return f"{self.trace_id}_{self._event_counter:06d}"

    def _append(self, event: Dict[str, Any]) -> None:
        self._events.append(event)
        if self.log_path:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=True) + "\n")

    # -- Selection events --

    def log_selection(
        self,
        turn_index: int,
        selected: Dict[str, str],
        budget: int,
        tokens_used: int,
        demands: List[Dict[str, str]],
        unmet_required: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": "before_model_call",
            "ts": _iso_now(),
            "turn_index": turn_index,
            "selection": {
                "budget": budget,
                "tokens_used": tokens_used,
                "selected": selected,
                "demands": demands,
            },
        }
        if unmet_required:
            event["selection"]["unmet_required"] = unmet_required
        self._append(event)
        return event

    # -- Fault events --

    def log_fault(self, fault: FaultEvent) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": "fault",
            "ts": fault.timestamp,
            "turn_index": fault.turn_index,
            "fault": fault.to_dict(),
        }
        self._append(event)
        return event

    def log_faults(self, faults: List[FaultEvent]) -> List[Dict[str, Any]]:
        return [self.log_fault(f) for f in faults]

    # -- Writeback events --

    def log_writeback(self, entry: WritebackEntry) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": f"writeback_{entry.status.value}",
            "ts": entry.timestamp,
            "writeback": entry.to_dict(),
        }
        self._append(event)
        return event

    # -- Lifecycle events --

    def log_lifecycle(
        self,
        event_type: str,
        turn_index: int,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": event_type,
            "ts": _iso_now(),
            "turn_index": turn_index,
        }
        if details:
            event["details"] = details
        self._append(event)
        return event

    # -- Tool events --

    def log_tool_call(
        self,
        turn_index: int,
        tool_name: str,
        signature_hash: str,
        cache_hit: bool = False,
        is_duplicate: bool = False,
    ) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": "after_tool_call",
            "ts": _iso_now(),
            "turn_index": turn_index,
            "tool": {
                "name": tool_name,
                "signature_hash": signature_hash,
                "cache_hit": cache_hit,
                "is_duplicate": is_duplicate,
            },
        }
        self._append(event)
        return event

    # -- Recall events --

    def log_recall(
        self,
        turn_index: int,
        backend: str,
        query: str,
        outcome: str,
        reason_code: Optional[str] = None,
        results_count: int = 0,
    ) -> Dict[str, Any]:
        event = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "event_id": self._next_id(),
            "event_type": "recall_attempt",
            "ts": _iso_now(),
            "turn_index": turn_index,
            "recall": {
                "backend": backend,
                "query": query,
                "outcome": outcome,
                "results_count": results_count,
            },
        }
        if reason_code:
            event["recall"]["reason_code"] = reason_code
        self._append(event)
        return event

    # -- Access --

    @property
    def events(self) -> List[Dict[str, Any]]:
        return list(self._events)

    @property
    def event_count(self) -> int:
        return len(self._events)

    def flush(self) -> None:
        """Ensure all events are written to disk (no-op if streaming)."""
        pass  # Events are written immediately in _append.
