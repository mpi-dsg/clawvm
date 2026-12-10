# SPDX-License-Identifier: MIT
"""Regression tests for ClawVM runtime writeback and selector invariants."""

from __future__ import annotations

import unittest

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.page_table import SessionPageTable
from clawvm_runtime.selector import CLAWVM_POLICY, Demand, PolicyConfig, select_representations
from clawvm_runtime.types import (
    LifecycleBoundary,
    Page,
    PageType,
    PinClass,
    RejectionReason,
    WritebackStatus,
)
from clawvm_runtime.writeback import WritebackEntry, WritebackJournal


class TestWritebackOptimisticConcurrency(unittest.TestCase):
    """Issue 1: prevent validation-to-commit stale-version races on set_with_version."""

    def test_batch_set_with_version_rejects_stale_second_commit(self) -> None:
        committed_callbacks = []
        journal = WritebackJournal(
            session_id="s1",
            on_commit=lambda e: committed_callbacks.append(e.entry_id),
        )

        # Seed key "plan_state" at committed version 1.
        seed = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "step": 0},
            evidence_ref="turn:0",
        )
        journal.validate(seed.entry_id)
        journal.commit(seed.entry_id)

        # Stage two concurrent updates against version 1 and validate both.
        e1 = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 1, "step": 1},
            evidence_ref="turn:1",
        )
        e2 = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 1, "step": 2},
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
        self.assertEqual(
            journal.rejections_by_reason.get(RejectionReason.DESTRUCTIVE_OP.value),
            1,
        )
        self.assertEqual(committed_callbacks, [seed.entry_id, e1.entry_id])

    def test_initial_version_mismatch_is_rejected(self) -> None:
        journal = WritebackJournal(session_id="s1")
        entry = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 3, "step": 1},
            evidence_ref="turn:0",
        )
        res = journal.validate(entry.entry_id)
        self.assertEqual(res.status, WritebackStatus.REJECTED)
        self.assertEqual(res.reason_code, RejectionReason.DESTRUCTIVE_OP.value)

    def test_sequential_set_with_version_advances_cleanly(self) -> None:
        journal = WritebackJournal(session_id="s1")
        for expected_v in range(3):
            entry = journal.stage(
                field_name="plan_state",
                op="set_with_version",
                value={"_version": expected_v, "step": expected_v},
                evidence_ref=f"turn:{expected_v}",
            )
            self.assertEqual(journal.validate(entry.entry_id).status, WritebackStatus.VALIDATED)
            self.assertEqual(journal.commit(entry.entry_id).status, WritebackStatus.COMMITTED)
        self.assertEqual(journal._committed_versions["plan_state"], 3)
        self.assertEqual(journal.commit_count, 3)
        self.assertEqual(journal.reject_count, 0)

    def test_commit_rechecks_hard_pin_policy_after_validation(self) -> None:
        journal = WritebackJournal(session_id="s1")
        entry = journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "step": 1},
            evidence_ref="turn:0",
            page_id="policy_root",
        )
        self.assertEqual(journal.validate(entry.entry_id).status, WritebackStatus.VALIDATED)

        # Page becomes hard-pinned between validation and commit.
        journal.hard_pinned_pages.add("policy_root")
        res = journal.commit(entry.entry_id)
        self.assertEqual(res.status, WritebackStatus.REJECTED)
        self.assertEqual(res.reason_code, RejectionReason.POLICY_DENIED.value)
        self.assertEqual(journal.commit_count, 0)
        self.assertEqual(journal.reject_count, 1)


class TestHardPinPropagation(unittest.TestCase):
    """Issue 2: propagate hard-pinned pages from ClawVMEngine to WritebackJournal."""

    def test_register_page_and_register_pages_propagate_hard_pins(self) -> None:
        engine = ClawVMEngine(session_id="s2")
        hard_a = Page(page_id="boot_a", type=PageType.BOOTSTRAP_POLICY, pin_class=PinClass.HARD)
        hard_b = Page(page_id="const_b", type=PageType.CONSTRAINT, pin_class=PinClass.HARD)
        soft_c = Page(page_id="plan_c", type=PageType.PLAN, pin_class=PinClass.SOFT)

        engine.register_page(hard_a)
        engine.register_pages([hard_b, soft_c])

        self.assertEqual(engine.writeback_journal.hard_pinned_pages, {"boot_a", "const_b"})

        # Paper Invariant 5: overwriting a hard-pinned page via set_with_version is denied.
        entry = engine.writeback_journal.stage(
            field_name="plan_state",
            op="set_with_version",
            value={"_version": 0, "override": True},
            evidence_ref="turn:1",
            page_id="boot_a",
        )
        validated = engine.writeback_journal.validate(entry.entry_id)
        self.assertEqual(validated.status, WritebackStatus.REJECTED)
        self.assertEqual(validated.reason_code, RejectionReason.POLICY_DENIED.value)

    def test_reregistering_page_as_non_hard_removes_hard_pin(self) -> None:
        engine = ClawVMEngine(session_id="s2")
        engine.register_page(Page(page_id="p1", type=PageType.CONSTRAINT, pin_class=PinClass.HARD))
        self.assertIn("p1", engine.writeback_journal.hard_pinned_pages)

        engine.register_page(Page(page_id="p1", type=PageType.CONSTRAINT, pin_class=PinClass.SOFT))
        self.assertNotIn("p1", engine.writeback_journal.hard_pinned_pages)


class TestSelectiveDirtyClearing(unittest.TestCase):
    """Issue 3: preserve dirty flags for pages whose lifecycle writeback is rejected."""

    def _make_engine_with_page(self, page_id: str = "plan_main") -> ClawVMEngine:
        engine = ClawVMEngine(session_id="s3", policy=CLAWVM_POLICY, budget=300)
        engine.register_page(
            Page(page_id=page_id, type=PageType.PLAN, pin_class=PinClass.SOFT, min_repr="pointer")
        )
        return engine

    def test_compaction_rejection_preserves_dirty_bit(self) -> None:
        engine = self._make_engine_with_page("plan_main")
        # Force writeback rejection at compaction boundary via scope restriction.
        engine.writeback_journal.allowed_scopes = {"project"}

        out = engine.process_turn(
            demands=[Demand(page_id="plan_main", required_repr="pointer")],
            dirty_page_ids={"plan_main"},
            compaction=True,
        )
        self.assertIn("plan_main", engine.page_table.dirty_pages)
        entry = engine.page_table.get_entry("plan_main")
        self.assertIsNotNone(entry)
        self.assertIsNone(entry.last_commit_boundary)
        self.assertEqual(out["writeback"]["compaction_committed"], 0)
        self.assertEqual(out["writeback"]["compaction_rejected"], 1)

    def test_reset_rejection_preserves_dirty_bit(self) -> None:
        engine = self._make_engine_with_page("plan_main")
        engine.writeback_journal.allowed_scopes = {"project"}

        out = engine.process_turn(
            demands=[Demand(page_id="plan_main", required_repr="pointer")],
            dirty_page_ids={"plan_main"},
            reset=True,
        )
        self.assertIn("plan_main", engine.page_table.dirty_pages)
        entry = engine.page_table.get_entry("plan_main")
        self.assertIsNotNone(entry)
        self.assertIsNone(entry.last_commit_boundary)
        self.assertEqual(out["writeback"]["reset_committed"], 0)
        self.assertEqual(out["writeback"]["reset_rejected"], 1)

    def test_partial_boundary_flush_clears_only_committed_pages(self) -> None:
        engine = ClawVMEngine(session_id="s3", policy=CLAWVM_POLICY, budget=300)
        engine.register_pages([
            Page(page_id="ok_page", type=PageType.PLAN, pin_class=PinClass.SOFT),
            Page(page_id="bad_page", type=PageType.PLAN, pin_class=PinClass.SOFT),
        ])

        def partial_flush(
            boundary: LifecycleBoundary,
            dirty_page_ids: set,
            page_contents=None,
        ):
            ok_entry = WritebackEntry(
                field_name="notes",
                op="append",
                value={"page_id": "ok_page"},
                scope="session",
                evidence_ref="page:ok_page",
                page_id="ok_page",
                status=WritebackStatus.COMMITTED,
                boundary=boundary.value,
            )
            bad_entry = WritebackEntry(
                field_name="notes",
                op="append",
                value={"page_id": "bad_page"},
                scope="session",
                evidence_ref="page:bad_page",
                page_id="bad_page",
                status=WritebackStatus.REJECTED,
                reason_code=RejectionReason.POLICY_DENIED.value,
                boundary=boundary.value,
            )
            return {"committed": [ok_entry], "rejected": [bad_entry]}

        engine.writeback_journal.flush_at_boundary = partial_flush  # type: ignore[method-assign]
        engine.process_turn(
            demands=[],
            dirty_page_ids={"ok_page", "bad_page"},
            compaction=True,
        )

        self.assertNotIn("ok_page", engine.page_table.dirty_pages)
        self.assertIn("bad_page", engine.page_table.dirty_pages)
        self.assertEqual(engine.page_table.get_entry("ok_page").last_commit_boundary, "compaction")
        self.assertIsNone(engine.page_table.get_entry("bad_page").last_commit_boundary)


class TestPhase2FrontierSelector(unittest.TestCase):
    """Issue 4: frontier-step upgrades must not drop feasible non-convex tiers."""

    def test_non_convex_single_page_reaches_structured(self) -> None:
        pt = SessionPageTable("s4")
        pt.add_page(
            Page(
                page_id="p1",
                type=PageType.EVIDENCE,
                pin_class=PinClass.NONE,
                min_repr="pointer",
                tokens={"pointer": 50, "structured": 60, "compressed": 120, "full": 200},
                base_utility=10.0,
                recompute_cost=0.0,
            )
        )
        policy = PolicyConfig(
            name="test_frontier",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        res = select_representations(page_table=pt, demands=[], policy=policy, budget=60)
        self.assertEqual(res.selected["p1"], "structured")
        self.assertEqual(res.tokens_used, 60)
        self.assertEqual(res.budget_remaining, 0)

    def test_non_convex_plan_page_reaches_compressed(self) -> None:
        pt = SessionPageTable("s4")
        pt.add_page(
            Page(
                page_id="plan_main",
                type=PageType.PLAN,
                pin_class=PinClass.SOFT,
                min_repr="pointer",
                tokens={"pointer": 8, "structured": 26, "compressed": 40, "full": 68},
                base_utility=5.5,
                recompute_cost=3.0,
            )
        )
        policy = PolicyConfig(
            name="test_frontier",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        res = select_representations(page_table=pt, demands=[], policy=policy, budget=40)
        self.assertEqual(res.selected["plan_main"], "compressed")
        self.assertEqual(res.tokens_used, 40)

    def test_missing_higher_tier_tokens_do_not_upgrade_for_free(self) -> None:
        pt = SessionPageTable("s4")
        pt.add_page(
            Page(
                page_id="partial",
                type=PageType.EVIDENCE,
                pin_class=PinClass.NONE,
                min_repr="pointer",
                tokens={"pointer": 10, "structured": 25},
                base_utility=5.0,
                recompute_cost=1.0,
            )
        )
        policy = PolicyConfig(
            name="test_frontier",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        res = select_representations(page_table=pt, demands=[], policy=policy, budget=100)
        self.assertEqual(res.selected["partial"], "structured")
        self.assertEqual(res.tokens_used, 25)

    def test_equal_marginal_cost_tiers_are_not_dropped(self) -> None:
        pt = SessionPageTable("s4")
        pt.add_page(
            Page(
                page_id="linear",
                type=PageType.EVIDENCE,
                pin_class=PinClass.NONE,
                min_repr="pointer",
                tokens={"pointer": 20, "structured": 40, "compressed": 60, "full": 80},
                base_utility=5.0,
                recompute_cost=1.0,
            )
        )
        policy = PolicyConfig(
            name="test_frontier",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        res = select_representations(page_table=pt, demands=[], policy=policy, budget=80)
        self.assertEqual(res.selected["linear"], "full")
        self.assertEqual(res.tokens_used, 80)

    def test_multi_page_frontier_respects_budget_and_deterministic_tie_break(self) -> None:
        pt = SessionPageTable("s4")
        # Identical scores and token profiles: Appendix A tie-break favors higher page_id ("p2" > "p1").
        for pid in ("p1", "p2"):
            pt.add_page(
                Page(
                    page_id=pid,
                    type=PageType.EVIDENCE,
                    pin_class=PinClass.NONE,
                    min_repr="pointer",
                    tokens={"pointer": 30, "structured": 35, "compressed": 80, "full": 120},
                    base_utility=5.0,
                    recompute_cost=1.0,
                )
            )
        policy = PolicyConfig(
            name="test_frontier",
            auto_pin_hard=False,
            prefetch_pointer=False,
            upgrade_mode="clawvm",
        )
        # Budget 35 fits p2 -> pointer (30) + p2 -> structured (5); p1 stays none.
        res = select_representations(page_table=pt, demands=[], policy=policy, budget=35)
        self.assertEqual(res.selected["p2"], "structured")
        self.assertEqual(res.selected["p1"], "none")
        self.assertEqual(res.tokens_used, 35)
        self.assertLessEqual(res.tokens_used, res.budget)


if __name__ == "__main__":
    unittest.main()
