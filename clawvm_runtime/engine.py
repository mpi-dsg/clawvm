# SPDX-License-Identifier: MIT
"""ClawVM Engine — ties together page table, selector, writeback, faults, and trace.

This is the top-level runtime that processes per-turn events through the
ClawVM pipeline: candidate extraction → representation selection → demand
checking → fault observation → lifecycle writeback → trace logging.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from .fault_observer import FaultEvent, FaultObserver
from .page_table import SessionPageTable
from .selector import CLAWVM_POLICY, Demand, PolicyConfig, SelectionResult, select_representations
from .trace import DecisionTrace
from .types import LifecycleBoundary, Page, PinClass
from .writeback import WritebackJournal


class ClawVMEngine:
    """Per-session ClawVM runtime engine.

    Orchestrates the full per-turn loop:
      1. Receive demands for this turn.
      2. Select representations under budget.
      3. Check demands against selection, emit faults.
      4. Handle lifecycle boundaries (compaction, reset).
      5. Log everything to the decision trace.
    """

    def __init__(
        self,
        session_id: str,
        policy: Optional[PolicyConfig] = None,
        budget: int = 300,
        trace_id: Optional[str] = None,
        log_path: Optional[Path] = None,
    ) -> None:
        self.session_id = session_id
        self.policy = policy or CLAWVM_POLICY
        self.budget = budget
        self._turn_index = 0

        self.page_table = SessionPageTable(session_id)
        self.fault_observer = FaultObserver(session_id)
        self.writeback_journal = WritebackJournal(session_id)
        self.trace = DecisionTrace(
            trace_id=trace_id or f"clawvm_{session_id}",
            session_id=session_id,
            log_path=log_path,
        )

    # -- Page management --

    def register_page(self, page: Page) -> None:
        self.page_table.add_page(page)
        if page.pin_class == PinClass.HARD:
            self.writeback_journal.hard_pinned_pages.add(page.page_id)
        else:
            self.writeback_journal.hard_pinned_pages.discard(page.page_id)

    def register_pages(self, pages: List[Page]) -> None:
        for p in pages:
            self.register_page(p)

    # -- Per-turn processing --

    def process_turn(
        self,
        demands: List[Demand],
        dirty_page_ids: Optional[Set[str]] = None,
        compaction: bool = False,
        reset: bool = False,
        recall: Optional[Dict[str, Any]] = None,
        tool_calls: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Process a single turn through the ClawVM pipeline.

        Args:
            demands: Page demands for this turn.
            dirty_page_ids: Pages modified this turn.
            compaction: Whether compaction fires this turn.
            reset: Whether session reset fires this turn.
            recall: Optional recall attempt result.
            tool_calls: Optional tool calls made this turn.

        Returns:
            Turn summary with selection, faults, writeback info.
        """
        turn = self._turn_index
        self._turn_index += 1
        turn_faults: List[FaultEvent] = []

        # Mark dirty pages.
        if dirty_page_ids:
            self.page_table.mark_dirty_many(dirty_page_ids)

        # Track tool calls.
        if tool_calls:
            for tc in tool_calls:
                sig = tc.get("signature", "")
                name = tc.get("name", "")
                if sig:
                    is_dup = self.page_table.record_tool_signature(sig)
                    self.trace.log_tool_call(
                        turn_index=turn,
                        tool_name=name,
                        signature_hash=sig,
                        is_duplicate=is_dup,
                    )

        # Select representations.
        result = select_representations(
            page_table=self.page_table,
            demands=demands,
            policy=self.policy,
            budget=self.budget,
        )

        # Log selection.
        self.trace.log_selection(
            turn_index=turn,
            selected=result.selected,
            budget=result.budget,
            tokens_used=result.tokens_used,
            demands=[{"page_id": d.page_id, "required_repr": d.required_repr} for d in demands],
            unmet_required=result.unmet_required if result.unmet_required else None,
        )

        # Update page table with selected representations.
        self.page_table.update_selected(result.selected)

        # Check demands → faults.
        for d in demands:
            page = self.page_table.get_page(d.page_id)
            if page is None:
                continue
            actual = result.selected.get(d.page_id, "none")
            faults = self.fault_observer.check_demand(
                page=page,
                selected_repr=actual,
                required_repr=d.required_repr,
                pointer_resolves_evidence=self.policy.pointer_resolves_evidence,
                turn_index=turn,
                seen_tool_signatures=self.page_table.seen_tool_signatures,
            )
            turn_faults.extend(faults)

        # Post-compaction bootstrap check.
        if self.page_table.after_compaction:
            bootstrap_faults = self.fault_observer.check_post_compaction_bootstrap(
                bootstrap_pages=self.page_table.bootstrap_pages(),
                selected=result.selected,
                turn_index=turn,
            )
            turn_faults.extend(bootstrap_faults)
            self.page_table.acknowledge_compaction()

        # Silent recall check.
        if recall:
            recall_fault = self.fault_observer.check_silent_recall(
                outcome=str(recall.get("outcome", "")),
                reason_code=recall.get("reason_code"),
                results_count=int(recall.get("results_count", 0)),
                turn_index=turn,
            )
            if recall_fault:
                turn_faults.append(recall_fault)
            self.trace.log_recall(
                turn_index=turn,
                backend=str(recall.get("backend", "")),
                query=str(recall.get("query", "")),
                outcome=str(recall.get("outcome", "")),
                reason_code=recall.get("reason_code"),
                results_count=int(recall.get("results_count", 0)),
            )

        # Log faults.
        self.trace.log_faults(turn_faults)

        # Handle lifecycle boundaries.
        writeback_info: Dict[str, Any] = {"compaction": False, "reset": False}

        if compaction:
            writeback_info["compaction"] = True
            dirty = self.page_table.dirty_pages
            if dirty:
                if self.policy.writeback_compaction:
                    wb_result = self.writeback_journal.flush_at_boundary(
                        boundary=LifecycleBoundary.COMPACTION,
                        dirty_page_ids=dirty,
                    )
                    for entry in wb_result["committed"]:
                        self.trace.log_writeback(entry)
                        if entry.page_id is not None:
                            self.page_table.clear_dirty(entry.page_id, "compaction")
                    for entry in wb_result["rejected"]:
                        self.trace.log_writeback(entry)
                    writeback_info["compaction_committed"] = len(wb_result["committed"])
                    writeback_info["compaction_rejected"] = len(wb_result["rejected"])
                else:
                    flush_fault = self.fault_observer.check_flush_miss(
                        dirty_page_ids=dirty,
                        writeback_happened=False,
                        boundary="compaction",
                        turn_index=turn,
                    )
                    if flush_fault:
                        turn_faults.append(flush_fault)
                        self.trace.log_fault(flush_fault)
                    self.page_table.clear_all_dirty()

            self.page_table.handle_compaction()
            self.trace.log_lifecycle("compaction_finalize", turn)

        if reset:
            writeback_info["reset"] = True
            dirty = self.page_table.dirty_pages
            if dirty:
                if self.policy.writeback_reset:
                    wb_result = self.writeback_journal.flush_at_boundary(
                        boundary=LifecycleBoundary.RESET,
                        dirty_page_ids=dirty,
                    )
                    for entry in wb_result["committed"]:
                        self.trace.log_writeback(entry)
                        if entry.page_id is not None:
                            self.page_table.clear_dirty(entry.page_id, "reset")
                    for entry in wb_result["rejected"]:
                        self.trace.log_writeback(entry)
                    writeback_info["reset_committed"] = len(wb_result["committed"])
                    writeback_info["reset_rejected"] = len(wb_result["rejected"])
                else:
                    flush_fault = self.fault_observer.check_flush_miss(
                        dirty_page_ids=dirty,
                        writeback_happened=False,
                        boundary="reset",
                        turn_index=turn,
                    )
                    if flush_fault:
                        turn_faults.append(flush_fault)
                        self.trace.log_fault(flush_fault)
                    self.page_table.clear_all_dirty()

            self.page_table.handle_reset()
            self.trace.log_lifecycle("before_reset", turn)

        # Update recency.
        demanded_ids = [d.page_id for d in demands]
        self.page_table.touch_recency(demanded_ids)

        return {
            "turn_index": turn,
            "tokens_used": result.tokens_used,
            "budget": result.budget,
            "faults": [f.to_dict() for f in turn_faults],
            "fault_count": len(turn_faults),
            "writeback": writeback_info,
            "selected": result.selected,
        }

    # -- Summary --

    def summary(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "policy": self.policy.name,
            "budget": self.budget,
            "turns_processed": self._turn_index,
            "faults": self.fault_observer.summary(),
            "writeback": self.writeback_journal.summary(),
            "trace_events": self.trace.event_count,
            "page_table": self.page_table.snapshot(),
        }
