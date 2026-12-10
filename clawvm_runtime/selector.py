# SPDX-License-Identifier: MIT
"""RepresentationSelector — two-phase deterministic prompt assembly under token budget.

Phase 1: satisfy hard invariants at minimum cost.
Phase 2: greedy representation upgrades by marginal utility per token.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .page_table import PageEntry, SessionPageTable
from .types import (
    Page,
    PageType,
    PinClass,
    REP_INDEX,
    coerce_rep,
    max_rep,
    next_rep,
    rep_meets,
)


@dataclass
class PolicyConfig:
    """Configuration knobs for the ClawVM selection policy."""

    name: str = "clawvm"
    auto_pin_hard: bool = True
    prefetch_pointer: bool = True
    writeback_compaction: bool = True
    writeback_reset: bool = True
    upgrade_mode: str = "clawvm"  # none | lru | recency | clawvm | oracle
    pointer_resolves_evidence: bool = True
    multisession_budget_scale: float = 1.0
    horizon: int = 0  # oracle lookahead turns

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "auto_pin_hard": self.auto_pin_hard,
            "prefetch_pointer": self.prefetch_pointer,
            "writeback_compaction": self.writeback_compaction,
            "writeback_reset": self.writeback_reset,
            "upgrade_mode": self.upgrade_mode,
            "pointer_resolves_evidence": self.pointer_resolves_evidence,
            "multisession_budget_scale": self.multisession_budget_scale,
            "horizon": self.horizon,
        }


CLAWVM_POLICY = PolicyConfig(name="clawvm")


@dataclass
class Demand:
    """A page demand for the current turn."""

    page_id: str
    required_repr: str = "pointer"


@dataclass
class SelectionResult:
    """Output of prompt assembly: selected representations and budget usage."""

    selected: Dict[str, str]
    tokens_used: int
    budget: int
    unmet_required: Dict[str, str]

    @property
    def budget_remaining(self) -> int:
        return max(self.budget - self.tokens_used, 0)


def _upgrade_score(
    policy: PolicyConfig,
    page: Page,
    recency: float,
    future_count: int = 0,
) -> float:
    """Per-page utility score for upgrade ranking (Appendix A of the paper).

    Paper formula:
        U_t(p,r) = w_pin·I_pin(p) + w_boot·I_boot(p) + w_plan·I_plan(p)
                 + w_rec·R_t(p) + w_scope·S(p) + w_rc·C(p,r)

    I_pin is computed from pin_class (hard=2.0, soft=0.6).  The remaining
    type/scope indicators (I_boot, I_plan, S) are encoded in page.base_utility,
    which is set per-page in workload definitions.  R_t is recency, C is
    recompute_cost.
    """
    base = page.base_utility
    recompute = page.recompute_cost
    mode = policy.upgrade_mode

    if mode == "none":
        return 0.0
    if mode == "lru":
        return recency
    if mode == "recency":
        return base + (0.9 * recency) + (0.1 * recompute)
    if mode == "clawvm":
        pin_boost = 2.0 if page.pin_class == PinClass.HARD else (0.6 if page.pin_class == PinClass.SOFT else 0.0)
        return base + pin_boost + (0.6 * recency) + (0.4 * recompute)
    if mode == "oracle":
        pin_boost = 2.0 if page.pin_class == PinClass.HARD else (0.6 if page.pin_class == PinClass.SOFT else 0.0)
        return base + pin_boost + (0.6 * recency) + (0.4 * recompute) + (2.2 * future_count)
    return base


def select_representations(
    page_table: SessionPageTable,
    demands: List[Demand],
    policy: PolicyConfig,
    budget: int,
    future_demand_fn: Any = None,
    turn_index: int = 0,
) -> SelectionResult:
    """Deterministic two-phase representation selection under a token budget.

    Phase 1: install hard-pinned pages and demanded pages at minimum representations.
    Phase 2: greedy upgrades by marginal utility per token.

    Args:
        page_table: Session page table with page metadata and recency.
        demands: List of page demands for this turn.
        policy: Policy configuration knobs.
        budget: Token budget for paged state.
        future_demand_fn: Optional callable(page_id, turn_index, horizon) -> int
            for oracle policies. Returns future demand count.
        turn_index: Current turn index (for oracle lookahead).

    Returns:
        SelectionResult with selected representations and budget usage.
    """
    entries = page_table.entries
    pages = {pid: e.page for pid, e in entries.items()}
    recency = page_table.recency_map()

    selected: Dict[str, str] = {pid: "none" for pid in pages}
    required: Dict[str, str] = {}

    # Phase 1a: auto-pin hard pages at their minimum representation.
    if policy.auto_pin_hard:
        for pid, page in pages.items():
            if page.pin_class == PinClass.HARD:
                min_r = coerce_rep(page.min_repr)
                required[pid] = max_rep(required.get(pid, "none"), min_r)

    # Phase 1b: satisfy explicit demands.
    for d in demands:
        page = pages.get(d.page_id)
        if page is None:
            continue
        req = coerce_rep(d.required_repr)
        min_r = coerce_rep(page.min_repr)
        required[d.page_id] = max_rep(required.get(d.page_id, "none"), max_rep(req, min_r))

    # Install required pages by priority (highest first).
    budget_left = max(budget, 0)
    required_items = sorted(
        required.items(),
        key=lambda kv: pages[kv[0]].priority_key(),
        reverse=True,
    )

    unmet_required: Dict[str, str] = {}
    for pid, rep in required_items:
        page = pages[pid]
        cost = page.token_cost(rep)
        if cost <= budget_left:
            selected[pid] = rep
            budget_left -= cost
        else:
            unmet_required[pid] = rep

    # Phase 1c: cheap pointer prefetch for high-recompute pages.
    if policy.prefetch_pointer:
        extras = sorted(
            pages.values(),
            key=lambda p: (p.recompute_cost, p.base_utility),
            reverse=True,
        )
        for page in extras:
            if selected.get(page.page_id, "none") != "none":
                continue
            pointer_cost = page.token_cost("pointer")
            if pointer_cost <= budget_left:
                selected[page.page_id] = "pointer"
                budget_left -= pointer_cost

    # Phase 2: frontier-step greedy upgrades.
    # Evaluate only each page's immediately reachable next representation so
    # unlocking a tier re-exposes its successor on non-convex token profiles.
    if policy.upgrade_mode != "none" and budget_left > 0:
        page_scores: Dict[str, float] = {}
        frontier: Dict[str, Tuple[float, str, int, int, str]] = {}

        for pid, page in pages.items():
            future_count = 0
            if policy.upgrade_mode == "oracle" and future_demand_fn is not None:
                future_count = future_demand_fn(pid, turn_index, policy.horizon)
            score = _upgrade_score(policy, page, recency.get(pid, 0.0), future_count)
            page_scores[pid] = score

            current = selected.get(pid, "none")
            nxt = next_rep(current)
            if nxt is not None:
                delta_tokens = page.token_cost(nxt) - page.token_cost(current)
                if 0 < delta_tokens <= budget_left:
                    frontier[pid] = (
                        score / float(delta_tokens),
                        pid,
                        REP_INDEX.get(nxt, 0),
                        delta_tokens,
                        nxt,
                    )

        # Pick highest marginal utility/token descending; deterministic
        # tie-break by (page_id, rep_level) as specified in Appendix A.
        while frontier:
            best = max(frontier.values(), key=lambda x: (x[0], x[1], x[2]))
            _ratio, pid, _rep_idx, delta_tokens, target_rep = best
            selected[pid] = target_rep
            budget_left -= delta_tokens

            page = pages[pid]
            nxt = next_rep(target_rep)
            if nxt is not None:
                next_delta = page.token_cost(nxt) - page.token_cost(target_rep)
                if 0 < next_delta <= budget_left:
                    frontier[pid] = (
                        page_scores[pid] / float(next_delta),
                        pid,
                        REP_INDEX.get(nxt, 0),
                        next_delta,
                        nxt,
                    )
                else:
                    del frontier[pid]
            else:
                del frontier[pid]

            unaffordable = [k for k, v in frontier.items() if v[3] > budget_left]
            for k in unaffordable:
                del frontier[k]

    tokens_used = max(budget, 0) - budget_left
    return SelectionResult(
        selected=selected,
        tokens_used=tokens_used,
        budget=budget,
        unmet_required=unmet_required,
    )
