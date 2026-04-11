# SPDX-License-Identifier: MIT
"""FaultObserver — instruments paging and lifecycle behavior with observable faults.

Detects six fault types:
  Working-set: refetch, duplicate_tool, pinned_invariant_miss, post_compaction_bootstrap
  Durability:  silent_recall, flush_miss
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from .page_table import SessionPageTable
from .types import (
    FaultType,
    Page,
    PageType,
    PinClass,
    coerce_rep,
    max_rep,
    rep_meets,
)


@dataclass
class FaultEvent:
    """A single observable fault."""

    fault_type: FaultType
    session_id: str
    page_id: Optional[str] = None
    turn_index: int = 0
    detail: str = ""
    timestamp: str = field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "fault_type": self.fault_type.value,
            "session_id": self.session_id,
            "turn_index": self.turn_index,
            "timestamp": self.timestamp,
        }
        if self.page_id:
            d["page_id"] = self.page_id
        if self.detail:
            d["detail"] = self.detail
        return d


class FaultObserver:
    """Observes page selection and lifecycle events, emitting fault events."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self._faults: List[FaultEvent] = []
        self._counts: Dict[str, int] = {ft.value: 0 for ft in FaultType}
        self._hits: int = 0
        self._demands: int = 0

    # -- Demand checking --

    def check_demand(
        self,
        page: Page,
        selected_repr: str,
        required_repr: str,
        pointer_resolves_evidence: bool,
        turn_index: int = 0,
        seen_tool_signatures: Optional[Set[str]] = None,
    ) -> List[FaultEvent]:
        """Check whether a page demand is satisfied. Returns any faults detected."""
        faults: List[FaultEvent] = []
        self._demands += 1

        actual = coerce_rep(selected_repr)
        required = max_rep(coerce_rep(required_repr), coerce_rep(page.min_repr))

        if rep_meets(actual, required):
            # Special case: evidence at pointer with non-resolving pointer.
            if (
                page.type == PageType.EVIDENCE
                and actual == "pointer"
                and not pointer_resolves_evidence
            ):
                faults.append(self._emit(
                    FaultType.REFETCH, page.page_id, turn_index,
                    "evidence at pointer but pointer does not resolve payload",
                ))
                if page.tool_signature and seen_tool_signatures is not None:
                    if page.tool_signature in seen_tool_signatures:
                        faults.append(self._emit(
                            FaultType.DUPLICATE_TOOL, page.page_id, turn_index,
                            f"tool signature already seen: {page.tool_signature[:16]}...",
                        ))
            else:
                self._hits += 1
        else:
            # Page not at required representation.
            if page.pin_class == PinClass.HARD or page.type in (
                PageType.BOOTSTRAP_POLICY, PageType.CONSTRAINT
            ):
                faults.append(self._emit(
                    FaultType.PINNED_INVARIANT_MISS, page.page_id, turn_index,
                    f"required={required} actual={actual}",
                ))
            if page.type == PageType.EVIDENCE:
                faults.append(self._emit(
                    FaultType.REFETCH, page.page_id, turn_index,
                    f"evidence below required repr: required={required} actual={actual}",
                ))
                if page.tool_signature and seen_tool_signatures is not None:
                    if page.tool_signature in seen_tool_signatures:
                        faults.append(self._emit(
                            FaultType.DUPLICATE_TOOL, page.page_id, turn_index,
                            f"tool signature already seen: {page.tool_signature[:16]}...",
                        ))

        return faults

    # -- Post-compaction bootstrap check --

    def check_post_compaction_bootstrap(
        self,
        bootstrap_pages: List[Page],
        selected: Dict[str, str],
        turn_index: int = 0,
    ) -> List[FaultEvent]:
        faults: List[FaultEvent] = []
        for page in bootstrap_pages:
            required = max_rep(coerce_rep(page.min_repr), "structured")
            actual = selected.get(page.page_id, "none")
            if not rep_meets(actual, required):
                faults.append(self._emit(
                    FaultType.POST_COMPACTION_BOOTSTRAP, page.page_id, turn_index,
                    f"bootstrap not re-established: required={required} actual={actual}",
                ))
        return faults

    # -- Silent recall check --

    def check_silent_recall(
        self,
        outcome: str,
        reason_code: Optional[str],
        results_count: int,
        turn_index: int = 0,
    ) -> Optional[FaultEvent]:
        outcome_lower = outcome.lower() if outcome else ""
        if results_count == 0 and outcome_lower in ("denied", "backend_error"):
            return self._emit(
                FaultType.SILENT_RECALL, None, turn_index,
                f"recall empty with outcome={outcome} reason={reason_code}",
            )
        return None

    # -- Flush miss check --

    def check_flush_miss(
        self,
        dirty_page_ids: Set[str],
        writeback_happened: bool,
        boundary: str,
        turn_index: int = 0,
    ) -> Optional[FaultEvent]:
        if dirty_page_ids and not writeback_happened:
            return self._emit(
                FaultType.FLUSH_MISS, None, turn_index,
                f"dirty pages at {boundary}: {sorted(dirty_page_ids)}",
            )
        return None

    # -- Metrics --

    @property
    def faults(self) -> List[FaultEvent]:
        return list(self._faults)

    @property
    def fault_counts(self) -> Dict[str, int]:
        return dict(self._counts)

    @property
    def total_faults(self) -> int:
        return sum(self._counts.values())

    @property
    def hits(self) -> int:
        return self._hits

    @property
    def demands(self) -> int:
        return self._demands

    @property
    def thrash_index(self) -> float:
        return float(self.total_faults) / float(self._hits + 1)

    def summary(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "total_faults": self.total_faults,
            "fault_counts": dict(self._counts),
            "hits": self._hits,
            "demands": self._demands,
            "thrash_index": round(self.thrash_index, 6),
        }

    # -- Internal --

    def _emit(
        self,
        fault_type: FaultType,
        page_id: Optional[str],
        turn_index: int,
        detail: str,
    ) -> FaultEvent:
        event = FaultEvent(
            fault_type=fault_type,
            session_id=self.session_id,
            page_id=page_id,
            turn_index=turn_index,
            detail=detail,
        )
        self._faults.append(event)
        self._counts[fault_type.value] += 1
        return event
