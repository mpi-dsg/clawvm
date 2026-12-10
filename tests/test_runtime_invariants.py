# SPDX-License-Identifier: MIT
"""Regression tests for ClawVM runtime writeback, lifecycle, and selector invariants."""

from __future__ import annotations

import random
import unittest
from typing import Any, Dict, List, Optional, Set

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.page_table import SessionPageTable
from clawvm_runtime.selector import PolicyConfig, select_representations
from clawvm_runtime.types import (
    LifecycleBoundary,
    Page,
    PageType,
    PinClass,
    RejectionReason,
    WritebackStatus,
    next_rep,
)
from clawvm_runtime.writeback import WritebackEntry, WritebackJournal


class TestWritebackCommitTimeRevalidation(unittest.TestCase):
    """Invariant 4 & 5: commit() must re-check OCC version and hard-pin state."""

    def test_batch_stale_version_second_entry_rejected(self) -> None:
        journal = WritebackJournal("sess_occ")

        seed = journal.stage(
            field_name="plan_state",
            op="append",
            value={"step": 0},
            scope="session",
            evidence_ref="turn:0",
        )
        journal.validate(seed.entry_id)
        journal.commit(seed.entry_id)
        self.assertEqual(journal._committed_versions["plan_state"], 1)

        # Stage two concurrent updates both based on committed version 1.
        e1 = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 1, "step": 1},
            scope="session",
            evidence_ref="turn:1",
        )
        e2 = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 1, "step": 2},
            scope="session",
            evidence_ref="turn:2",
        )

        validated = journal.validate_all_staged()
        self.assertEqual([e.status for e in validated], [WritebackStatus.VALIDATED, WritebackStatus.VALIDATED])

        committed = journal.commit_all_validated()
        self.assertEqual([e.entry_id for e in committed], [e1.entry_id])
        self.assertEqual(e1.status, WritebackStatus.COMMITTED)
        self.assertEqual(e2.status, WritebackStatus.REJECTED)
        self.assertEqual(e2.reason_code, RejectionReason.DESTRUCTIVE_OP.value)
        self.assertEqual(journal._committed_versions["plan_state"], 2)
        self.assertEqual(journal.commit_count, 2)
        self.assertEqual(journal.reject_count, 1)
        self.assertEqual(journal.rejections_by_reason[RejectionReason.DESTRUCTIVE_OP.value], 1)

    def test_initial_version_mismatch_rejected(self) -> None:
        journal = WritebackJournal("sess_init_v")

        bad = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 3, "step": 1},
            scope="session",
            evidence_ref="turn:0",
        )
        journal.validate(bad.entry_id)
        self.assertEqual(bad.status, WritebackStatus.REJECTED)
        self.assertEqual(bad.reason_code, RejectionReason.DESTRUCTIVE_OP.value)

        ok = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "step": 1},
            scope="session",
            evidence_ref="turn:1",
        )
        journal.validate(ok.entry_id)
        journal.commit(ok.entry_id)
        self.assertEqual(ok.status, WritebackStatus.COMMITTED)
        self.assertEqual(journal._committed_versions["plan_state"], 1)

    def test_commit_rechecks_hard_pin_added_after_validation(self) -> None:
        committed_callbacks: List[str] = []
        journal = WritebackJournal(
            "sess_pin_race",
            on_commit=lambda e: committed_callbacks.append(e.entry_id),
        )

        entry = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "step": 1},
            scope="session",
            evidence_ref="turn:1",
            page_id="p_guard",
        )
        journal.validate(entry.entry_id)
        self.assertEqual(entry.status, WritebackStatus.VALIDATED)

        # Page becomes hard-pinned between validate() and commit().
        journal.hard_pinned_pages.add("p_guard")
        result = journal.commit(entry.entry_id)

        self.assertEqual(result.status, WritebackStatus.REJECTED)
        self.assertEqual(result.reason_code, RejectionReason.POLICY_DENIED.value)
        self.assertEqual(committed_callbacks, [])
        self.assertEqual(journal.commit_count, 0)
        self.assertEqual(journal.reject_count, 1)

    def test_append_and_merge_batch_commit_succeeds(self) -> None:
        journal = WritebackJournal("sess_append")
        e1 = journal.stage("notes", "append", {"a": 1}, evidence_ref="turn:1")
        e2 = journal.stage("notes", "merge", {"b": 2}, evidence_ref="turn:2")
        journal.validate_all_staged()
        committed = journal.commit_all_validated()
        self.assertEqual([e.entry_id for e in committed], [e1.entry_id, e2.entry_id])
        self.assertEqual(journal._committed_versions["notes"], 2)


class TestEngineHardPinPropagation(unittest.TestCase):
    """Invariant 5: ClawVMEngine must sync hard-pinned pages to WritebackJournal."""

    def test_register_page_propagates_hard_pin(self) -> None:
        engine = ClawVMEngine("sess_pin_single")
        hard_page = Page(
            page_id="policy_core",
            type=PageType.BOOTSTRAP_POLICY,
            pin_class=PinClass.HARD,
        )
        engine.register_page(hard_page)
        self.assertIn("policy_core", engine.writeback_journal.hard_pinned_pages)

        entry = engine.writeback_journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "override": True},
            scope="session",
            evidence_ref="turn:1",
            page_id="policy_core",
        )
        engine.writeback_journal.validate(entry.entry_id)
        self.assertEqual(entry.status, WritebackStatus.REJECTED)
        self.assertEqual(entry.reason_code, RejectionReason.POLICY_DENIED.value)

    def test_register_pages_and_downgrade_sync(self) -> None:
        engine = ClawVMEngine("sess_pin_batch")
        p_hard = Page(page_id="p_hard", type=PageType.CONSTRAINT, pin_class=PinClass.HARD)
        p_soft = Page(page_id="p_soft", type=PageType.PLAN, pin_class=PinClass.SOFT)
        engine.register_pages([p_hard, p_soft])

        self.assertEqual(engine.writeback_journal.hard_pinned_pages, {"p_hard"})

        # Re-registering as non-hard should remove the stale hard-pin entry.
        engine.register_page(Page(page_id="p_hard", type=PageType.CONSTRAINT, pin_class=PinClass.SOFT))
        self.assertNotIn("p_hard", engine.writeback_journal.hard_pinned_pages)


class _MixedOutcomeJournal(WritebackJournal):
    """Test helper that rejects writeback for a chosen page_id while committing others."""

    def __init__(self, session_id: str, reject_page_id: str) -> None:
        super().__init__(session_id)
        self._reject_page_id = reject_page_id

    def flush_at_boundary(
        self,
        boundary: LifecycleBoundary,
        dirty_page_ids: Set[str],
        page_contents: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, List[WritebackEntry]]:
        committed: List[WritebackEntry] = []
        rejected: List[WritebackEntry] = []
        for pid in sorted(dirty_page_ids):
            entry = self.stage(
                field_name="notes",
                op="append",
                value=(page_contents or {}).get(pid, {"page_id": pid}),
                scope="forbidden_scope" if pid == self._reject_page_id else "session",
                evidence_ref=f"page:{pid}",
                page_id=pid,
                boundary=boundary.value,
            )
            res = self.validate(entry.entry_id)
            if res.status == WritebackStatus.VALIDATED:
                res = self.commit(entry.entry_id)
            if res.status == WritebackStatus.COMMITTED:
                committed.append(res)
            else:
                rejected.append(res)
        return {"committed": committed, "rejected": rejected}


class TestSelectiveDirtyClearing(unittest.TestCase):
    """Lifecycle boundaries must only clear dirty bits for committed pages."""

    def _make_engine_with_mixed_journal(self, session_id: str) -> ClawVMEngine:
        engine = ClawVMEngine(session_id)
        engine.writeback_journal = _MixedOutcomeJournal(session_id, reject_page_id="p_bad")
        engine.register_pages([
            Page(page_id="p_ok", type=PageType.PLAN, pin_class=PinClass.SOFT),
            Page(page_id="p_bad", type=PageType.PLAN, pin_class=PinClass.SOFT),
        ])
        return engine

    def test_compaction_preserves_rejected_dirty_and_clears_committed(self) -> None:
        engine = self._make_engine_with_mixed_journal("sess_compact")
        turn = engine.process_turn(
            demands=[],
            dirty_page_ids={"p_ok", "p_bad"},
            compaction=True,
        )

        self.assertEqual(turn["writeback"]["compaction_committed"], 1)
        self.assertEqual(turn["writeback"]["compaction_rejected"], 1)
        self.assertEqual(engine.page_table.dirty_pages, {"p_bad"})
        self.assertEqual(engine.page_table.entries["p_ok"].last_commit_boundary, "compaction")
        self.assertIsNone(engine.page_table.entries["p_bad"].last_commit_boundary)

    def test_reset_preserves_rejected_dirty_and_clears_committed(self) -> None:
        engine = self._make_engine_with_mixed_journal("sess_reset")
        turn = engine.process_turn(
            demands=[],
            dirty_page_ids={"p_ok", "p_bad"},
            reset=True,
        )

        self.assertEqual(turn["writeback"]["reset_committed"], 1)
        self.assertEqual(turn["writeback"]["reset_rejected"], 1)
        self.assertEqual(engine.page_table.dirty_pages, {"p_bad"})
        self.assertEqual(engine.page_table.entries["p_ok"].last_commit_boundary, "reset")
        self.assertIsNone(engine.page_table.entries["p_bad"].last_commit_boundary)

    def test_full_rejection_at_compaction_preserves_all_dirty_pages(self) -> None:
        engine = ClawVMEngine("sess_all_reject")
        engine.writeback_journal.allowed_scopes = set()
        engine.register_page(Page(page_id="p1", type=PageType.PLAN))

        turn = engine.process_turn(demands=[], dirty_page_ids={"p1"}, compaction=True)
        self.assertEqual(turn["writeback"]["compaction_committed"], 0)
        self.assertEqual(turn["writeback"]["compaction_rejected"], 1)
        self.assertEqual(engine.page_table.dirty_pages, {"p1"})


class TestSelectorFrontierPhase2(unittest.TestCase):
    """Phase-2 frontier greedy selection must not drop feasible upgrades on non-convex profiles."""

    def test_non_convex_profile_reaches_feasible_higher_tier(self) -> None:
        pt = SessionPageTable("sess_nonconvex")
        pt.add_page(
            Page(
                page_id="p1",
                type=PageType.EVIDENCE,
                pin_class=PinClass.NONE,
                tokens={"pointer": 50, "structured": 60, "compressed": 120, "full": 200},
                base_utility=10.0,
                recompute_cost=0.0,
            )
        )
        policy = PolicyConfig(
            name="clawvm_test",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        res = select_representations(pt, demands=[], policy=policy, budget=60)
        self.assertEqual(res.selected["p1"], "structured")
        self.assertEqual(res.tokens_used, 60)
        self.assertEqual(res.budget_remaining, 0)

    def test_convex_tie_break_is_deterministic_descending(self) -> None:
        pt = SessionPageTable("sess_tie")
        for pid in ("page_a", "page_b"):
            pt.add_page(
                Page(
                    page_id=pid,
                    type=PageType.EVIDENCE,
                    pin_class=PinClass.NONE,
                    tokens={"pointer": 10, "structured": 30, "compressed": 60, "full": 100},
                    base_utility=5.0,
                    recompute_cost=1.0,
                )
            )
        policy = PolicyConfig(
            name="clawvm_tie",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        # Budget only fits one pointer upgrade; Appendix A tie-break prefers higher page_id.
        res = select_representations(pt, demands=[], policy=policy, budget=10)
        self.assertEqual(res.selected["page_b"], "pointer")
        self.assertEqual(res.selected["page_a"], "none")
        self.assertEqual(res.tokens_used, 10)

    def test_randomized_non_convex_budget_safety_and_no_stranded_upgrades(self) -> None:
        rng = random.Random(2026)
        policy = PolicyConfig(
            name="clawvm_rand",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )

        for trial in range(200):
            pt = SessionPageTable(f"sess_rand_{trial}")
            n_pages = rng.randint(1, 6)
            for idx in range(n_pages):
                d1 = rng.randint(5, 60)
                d2 = rng.randint(1, 40)
                d3 = rng.randint(1, 40)
                d4 = rng.randint(1, 40)
                pt.add_page(
                    Page(
                        page_id=f"p_{idx}",
                        type=PageType.EVIDENCE,
                        pin_class=PinClass.NONE,
                        tokens={
                            "pointer": d1,
                            "structured": d1 + d2,
                            "compressed": d1 + d2 + d3,
                            "full": d1 + d2 + d3 + d4,
                        },
                        base_utility=rng.uniform(1.0, 10.0),
                        recompute_cost=rng.uniform(0.0, 5.0),
                    )
                )
            budget = rng.randint(10, 250)
            res = select_representations(pt, demands=[], policy=policy, budget=budget)

            actual_tokens = sum(
                entry.page.token_cost(res.selected[pid])
                for pid, entry in pt.entries.items()
            )
            self.assertEqual(res.tokens_used, actual_tokens)
            self.assertLessEqual(res.tokens_used, budget)

            # No page should have an affordable positive-delta next tier left unused.
            remaining = budget - res.tokens_used
            for pid, entry in pt.entries.items():
                cur = res.selected[pid]
                nxt = next_rep(cur)
                if nxt is not None:
                    delta = entry.page.token_cost(nxt) - entry.page.token_cost(cur)
                    if delta > 0:
                        self.assertGreater(
                            delta,
                            remaining,
                            f"Trial {trial}: page {pid} left affordable upgrade {cur}->{nxt} "
                            f"(delta={delta}, remaining={remaining})",
                        )


if __name__ == "__main__":
    unittest.main()
