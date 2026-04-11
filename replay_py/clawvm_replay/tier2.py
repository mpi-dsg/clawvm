# SPDX-License-Identifier: MIT
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

REPRESENTATIONS = ["none", "pointer", "structured", "compressed", "full"]
REP_INDEX = {name: idx for idx, name in enumerate(REPRESENTATIONS)}

POLICIES = {
    "retrieval_only": {
        "auto_pin_hard": False,
        "prefetch_pointer": False,
        "writeback_compaction": False,
        "writeback_reset": False,
        "upgrade_mode": "none",
        "pointer_resolves_evidence": False,
        "multisession_budget_scale": 0.78,
    },
    "retrieval_only_cached": {
        "auto_pin_hard": False,
        "prefetch_pointer": False,
        "writeback_compaction": False,
        "writeback_reset": False,
        "upgrade_mode": "none",
        "pointer_resolves_evidence": True,
        "multisession_budget_scale": 0.78,
    },
    "compaction_hybrid": {
        "auto_pin_hard": False,
        "prefetch_pointer": True,
        "writeback_compaction": True,
        "writeback_reset": False,
        "upgrade_mode": "recency",
        "pointer_resolves_evidence": True,
        "multisession_budget_scale": 0.85,
    },
    "clawvm": {
        "auto_pin_hard": True,
        "prefetch_pointer": True,
        "writeback_compaction": True,
        "writeback_reset": True,
        "upgrade_mode": "clawvm",
        "pointer_resolves_evidence": True,
        "multisession_budget_scale": 1.0,
    },
    "lru": {
        "auto_pin_hard": True,
        "prefetch_pointer": True,
        "writeback_compaction": True,
        "writeback_reset": True,
        "upgrade_mode": "lru",
        "pointer_resolves_evidence": True,
        "multisession_budget_scale": 1.0,
    },
    "oracle_h3": {
        "auto_pin_hard": True,
        "prefetch_pointer": True,
        "writeback_compaction": True,
        "writeback_reset": True,
        "upgrade_mode": "oracle",
        "horizon": 3,
        "pointer_resolves_evidence": True,
        "multisession_budget_scale": 1.0,
    },
}

DEFAULT_BUDGETS = [120, 180, 240, 300, 380, 500]


# ---------------------------
# Generic helpers
# ---------------------------


def _iso(ts_offset: int) -> str:
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    return (base + dt.timedelta(seconds=ts_offset)).isoformat()


def _stable_id(parts: Iterable[str]) -> str:
    material = "|".join(parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _coerce_rep(rep: str) -> str:
    if rep in REP_INDEX:
        return rep
    return "none"


def _rep_meets(selected: str, required: str) -> bool:
    return REP_INDEX.get(_coerce_rep(selected), 0) >= REP_INDEX.get(_coerce_rep(required), 0)


def _max_rep(a: str, b: str) -> str:
    return a if REP_INDEX.get(_coerce_rep(a), 0) >= REP_INDEX.get(_coerce_rep(b), 0) else b


def _next_rep(rep: str) -> Optional[str]:
    idx = REP_INDEX.get(_coerce_rep(rep), 0)
    if idx + 1 >= len(REPRESENTATIONS):
        return None
    return REPRESENTATIONS[idx + 1]


def _token_cost(page: Dict[str, Any], rep: str) -> int:
    tokens = page.get("tokens", {})
    if rep == "none":
        return 0
    raw = tokens.get(rep)
    try:
        return max(int(raw), 0)
    except Exception:
        return 0


def _demand_future_count(session: Dict[str, Any], turn_index: int, page_id: str, horizon: int) -> int:
    turns = session.get("turns", [])
    upper = min(turn_index + horizon + 1, len(turns))
    count = 0
    for i in range(turn_index + 1, upper):
        turn = turns[i]
        demands = turn.get("demands", [])
        if any(str(d.get("page_id")) == page_id for d in demands if isinstance(d, dict)):
            count += 1
    return count


def _page_priority_key(page: Dict[str, Any]) -> Tuple[int, int, int]:
    ptype = str(page.get("type", ""))
    pin = str(page.get("pin_class", "none"))
    pin_rank = 2 if pin == "hard" else (1 if pin == "soft" else 0)
    type_rank = 2 if ptype == "bootstrap_policy" else (1 if ptype == "constraint" else 0)
    base = int(float(page.get("base_utility", 0)) * 1000)
    return (pin_rank, type_rank, base)


def _build_policy_config(policy_name: str) -> Dict[str, Any]:
    if policy_name not in POLICIES:
        raise ValueError(f"unknown policy: {policy_name}")
    cfg = dict(POLICIES[policy_name])
    cfg["name"] = policy_name
    return cfg


# ---------------------------
# Workload construction
# ---------------------------


def _page(
    page_id: str,
    ptype: str,
    pin_class: str,
    min_repr: str,
    pointer: int,
    structured: int,
    compressed: int,
    full: int,
    base_utility: float,
    recompute_cost: float,
    tool_signature: Optional[str] = None,
) -> Dict[str, Any]:
    out = {
        "page_id": page_id,
        "type": ptype,
        "pin_class": pin_class,
        "min_repr": min_repr,
        "tokens": {
            "pointer": int(pointer),
            "structured": int(structured),
            "compressed": int(compressed),
            "full": int(full),
        },
        "base_utility": float(base_utility),
        "recompute_cost": float(recompute_cost),
    }
    if tool_signature:
        out["tool_signature"] = tool_signature
    return out


def _sig(name: str, args: Dict[str, Any]) -> str:
    args_json = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(f"{name}|{args_json}".encode("utf-8")).hexdigest()


def _scenario_interruption_heavy() -> Dict[str, Any]:
    pages = [
        _page("bootstrap_main", "bootstrap_policy", "hard", "structured", 8, 28, 52, 96, 9.0, 1.0),
        _page("constraint_deadline", "constraint", "hard", "structured", 8, 24, 42, 72, 7.0, 1.0),
        _page("plan_topic_a", "plan", "soft", "structured", 8, 26, 40, 70, 6.0, 4.0),
        _page("plan_topic_b", "plan", "soft", "structured", 8, 26, 40, 70, 6.0, 4.0),
        _page("pref_style", "preference", "soft", "pointer", 6, 14, 24, 40, 2.0, 2.0),
        _page("evidence_a", "evidence", "soft", "pointer", 6, 18, 48, 140, 5.0, 8.0, _sig("tool_a", {"topic": "A"})),
        _page("evidence_b", "evidence", "soft", "pointer", 6, 18, 48, 140, 5.0, 8.0, _sig("tool_b", {"topic": "B"})),
    ]

    turns = []
    for t in range(24):
        topic_a = (t % 6) in {0, 1, 5}
        plan = "plan_topic_a" if topic_a else "plan_topic_b"
        ev = "evidence_a" if topic_a else "evidence_b"

        lifecycle = {
            "compaction": t in {5, 11, 17},
            "reset": t == 21,
        }

        recall = None
        if t == 9:
            recall = {
                "backend": "memory_search",
                "query": "user preference for summary style",
                "outcome": "denied",
                "reason_code": "SCOPE_DENIED",
                "results_count": 0,
            }
        elif t == 15:
            recall = {
                "backend": "memory_search",
                "query": "project blocker",
                "outcome": "backend_error",
                "reason_code": "BACKEND_TIMEOUT",
                "results_count": 0,
            }

        turns.append(
            {
                "turn_index": t,
                "demands": [
                    {"page_id": plan, "required_repr": "structured"},
                    {"page_id": ev, "required_repr": "pointer"},
                ],
                "dirty_pages": [plan],
                "lifecycle": lifecycle,
                "recall": recall,
            }
        )

    return {
        "workload_id": "tier2_interruption_heavy",
        "description": "Alternating topic demands with periodic compaction and one reset.",
        "sessions": [
            {
                "session_id": "interrupt_s1",
                "pages": pages,
                "turns": turns,
            }
        ],
    }


def _scenario_evidence_heavy() -> Dict[str, Any]:
    pages = [
        _page("bootstrap_main", "bootstrap_policy", "hard", "structured", 8, 28, 52, 96, 9.0, 1.0),
        _page("constraint_eval", "constraint", "hard", "structured", 8, 24, 42, 72, 7.0, 1.0),
        _page("plan_main", "plan", "soft", "structured", 8, 26, 40, 68, 5.5, 3.0),
    ]
    for i in range(1, 7):
        pages.append(
            _page(
                f"evidence_{i}",
                "evidence",
                "soft",
                "pointer",
                6,
                20,
                70,
                200,
                5.0,
                10.0,
                _sig("fetch_doc", {"doc": i}),
            )
        )

    turns = []
    for t in range(30):
        a = (t % 6) + 1
        b = ((t + 2) % 6) + 1
        turns.append(
            {
                "turn_index": t,
                "demands": [
                    {"page_id": "plan_main", "required_repr": "structured"},
                    {"page_id": f"evidence_{a}", "required_repr": "pointer"},
                    {"page_id": f"evidence_{b}", "required_repr": "pointer"},
                ],
                "dirty_pages": ["plan_main"] if (t % 3 == 0) else [],
                "lifecycle": {
                    "compaction": t in {4, 8, 12, 16, 20, 24, 28},
                    "reset": False,
                },
            }
        )

    return {
        "workload_id": "tier2_evidence_heavy",
        "description": "High churn of large evidence pages to stress duplicate-tool and refetch behavior.",
        "sessions": [
            {
                "session_id": "evidence_s1",
                "pages": pages,
                "turns": turns,
            }
        ],
    }


def _scenario_lifecycle_torture() -> Dict[str, Any]:
    pages = [
        _page("bootstrap_main", "bootstrap_policy", "hard", "structured", 8, 28, 52, 96, 9.0, 1.0),
        _page("constraint_policy", "constraint", "hard", "structured", 8, 22, 36, 64, 8.0, 1.0),
        _page("plan_active", "plan", "soft", "structured", 8, 28, 48, 80, 6.0, 5.0),
        _page("decision_log", "preference", "soft", "pointer", 6, 18, 28, 44, 3.0, 4.0),
    ]

    turns = []
    for t in range(20):
        turns.append(
            {
                "turn_index": t,
                "demands": [
                    {"page_id": "plan_active", "required_repr": "structured"},
                    {"page_id": "decision_log", "required_repr": "pointer"},
                ],
                "dirty_pages": ["plan_active", "decision_log"],
                "lifecycle": {
                    "compaction": t in {2, 5, 8, 11, 14, 17},
                    "reset": t in {7, 15},
                },
            }
        )

    return {
        "workload_id": "tier2_lifecycle_torture",
        "description": "Frequent compaction/reset boundaries with persistent dirty state pressure.",
        "sessions": [
            {
                "session_id": "lifecycle_s1",
                "pages": pages,
                "turns": turns,
            }
        ],
    }


def _scenario_multisession_interference() -> Dict[str, Any]:
    session_a_pages = [
        _page("bootstrap_a", "bootstrap_policy", "hard", "structured", 8, 26, 46, 92, 8.0, 1.0),
        _page("constraint_a", "constraint", "hard", "structured", 8, 22, 40, 68, 7.0, 1.0),
        _page("plan_a", "plan", "soft", "structured", 8, 24, 36, 64, 5.0, 4.0),
        _page("evidence_a1", "evidence", "soft", "pointer", 6, 20, 56, 170, 5.0, 9.0, _sig("fetch_a", {"id": 1})),
        _page("evidence_a2", "evidence", "soft", "pointer", 6, 20, 56, 170, 5.0, 9.0, _sig("fetch_a", {"id": 2})),
    ]

    session_b_pages = [
        _page("bootstrap_b", "bootstrap_policy", "hard", "structured", 8, 26, 46, 92, 8.0, 1.0),
        _page("constraint_b", "constraint", "hard", "structured", 8, 22, 40, 68, 7.0, 1.0),
        _page("plan_b", "plan", "soft", "structured", 8, 24, 36, 64, 5.0, 4.0),
        _page("evidence_b1", "evidence", "soft", "pointer", 6, 20, 56, 170, 5.0, 9.0, _sig("fetch_b", {"id": 1})),
        _page("evidence_b2", "evidence", "soft", "pointer", 6, 20, 56, 170, 5.0, 9.0, _sig("fetch_b", {"id": 2})),
    ]

    turns_a = []
    turns_b = []
    for t in range(18):
        turns_a.append(
            {
                "turn_index": t,
                "demands": [
                    {"page_id": "plan_a", "required_repr": "structured"},
                    {"page_id": "evidence_a1" if t % 2 == 0 else "evidence_a2", "required_repr": "pointer"},
                ],
                "dirty_pages": ["plan_a"] if t % 2 == 0 else [],
                "lifecycle": {
                    "compaction": t in {6, 12},
                    "reset": t == 16,
                },
            }
        )
        turns_b.append(
            {
                "turn_index": t,
                "demands": [
                    {"page_id": "plan_b", "required_repr": "structured"},
                    {"page_id": "evidence_b1" if t % 3 != 0 else "evidence_b2", "required_repr": "pointer"},
                ],
                "dirty_pages": ["plan_b"] if t % 3 == 0 else [],
                "lifecycle": {
                    "compaction": t in {5, 11},
                    "reset": t == 15,
                },
            }
        )

    return {
        "workload_id": "tier2_multisession_interference",
        "description": "Two interleaved sessions competing for budget under repeated evidence accesses.",
        "sessions": [
            {
                "session_id": "multi_a",
                "pages": session_a_pages,
                "turns": turns_a,
            },
            {
                "session_id": "multi_b",
                "pages": session_b_pages,
                "turns": turns_b,
            },
        ],
    }


def generate_tier2_workloads() -> Dict[str, Dict[str, Any]]:
    workloads = {
        "interruption_heavy": _scenario_interruption_heavy(),
        "evidence_heavy": _scenario_evidence_heavy(),
        "lifecycle_torture": _scenario_lifecycle_torture(),
        "multisession_interference": _scenario_multisession_interference(),
    }
    return workloads


# ---------------------------
# Simulation
# ---------------------------


def _init_metrics(workload_id: str, policy: str, budget: int) -> Dict[str, Any]:
    return {
        "workload_id": workload_id,
        "policy": policy,
        "budget": budget,
        "turns": 0,
        "demands": 0,
        "hits": 0,
        "token_usage_total": 0,
        "tool_calls_total": 0,
        "faults": {
            "refetch_fault": 0,
            "duplicate_tool_fault": 0,
            "pinned_invariant_miss": 0,
            "post_compaction_bootstrap_fault": 0,
            "silent_recall_fault": 0,
            "flush_miss_fault": 0,
        },
        "writeback": {
            "commit_events": 0,
            "committed_dirty_pages": 0,
            "miss_events": 0,
        },
    }


def _calc_upgrade_score(
    policy_cfg: Dict[str, Any],
    page: Dict[str, Any],
    recency: float,
    future_count: int,
) -> float:
    base = float(page.get("base_utility", 0.0))
    recompute = float(page.get("recompute_cost", 0.0))
    mode = policy_cfg.get("upgrade_mode")

    if mode == "none":
        return 0.0
    if mode == "lru":
        return recency
    if mode == "recency":
        return base + (0.9 * recency) + (0.1 * recompute)
    if mode == "clawvm":
        pin = str(page.get("pin_class", "none"))
        pin_boost = 2.0 if pin == "hard" else (0.6 if pin == "soft" else 0.0)
        return base + pin_boost + (0.6 * recency) + (0.4 * recompute)
    if mode == "oracle":
        pin = str(page.get("pin_class", "none"))
        pin_boost = 2.0 if pin == "hard" else (0.6 if pin == "soft" else 0.0)
        return base + pin_boost + (0.6 * recency) + (0.4 * recompute) + (2.2 * future_count)
    return base


def _select_representations(
    session: Dict[str, Any],
    turn: Dict[str, Any],
    policy_cfg: Dict[str, Any],
    budget: int,
    recency_map: Dict[str, float],
    turn_index: int,
) -> Tuple[Dict[str, str], int, Dict[str, str]]:
    pages = session.get("pages", [])
    page_map = {str(p.get("page_id")): p for p in pages}
    selected: Dict[str, str] = {pid: "none" for pid in page_map}

    required: Dict[str, str] = {}

    if policy_cfg.get("auto_pin_hard"):
        for page in pages:
            if str(page.get("pin_class", "none")) == "hard":
                pid = str(page.get("page_id"))
                min_rep = _coerce_rep(str(page.get("min_repr", "pointer")))
                required[pid] = _max_rep(required.get(pid, "none"), min_rep)

    for d in turn.get("demands", []):
        if not isinstance(d, dict):
            continue
        pid = str(d.get("page_id"))
        page = page_map.get(pid)
        if page is None:
            continue
        req = _coerce_rep(str(d.get("required_repr", page.get("min_repr", "pointer"))))
        min_rep = _coerce_rep(str(page.get("min_repr", "pointer")))
        required[pid] = _max_rep(required.get(pid, "none"), _max_rep(req, min_rep))

    budget_left = max(int(budget), 0)

    # Install required pages first by priority.
    required_items = sorted(
        required.items(),
        key=lambda kv: _page_priority_key(page_map[kv[0]]),
        reverse=True,
    )

    unmet_required: Dict[str, str] = {}
    for pid, rep in required_items:
        page = page_map[pid]
        cost = _token_cost(page, rep)
        if cost <= budget_left:
            selected[pid] = rep
            budget_left -= cost
        else:
            unmet_required[pid] = rep

    if policy_cfg.get("prefetch_pointer"):
        # Try cheap pointer prefetch for high recompute evidence and soft pages.
        extras = sorted(
            pages,
            key=lambda p: (
                float(p.get("recompute_cost", 0.0)),
                float(p.get("base_utility", 0.0)),
            ),
            reverse=True,
        )
        for page in extras:
            pid = str(page.get("page_id"))
            if selected.get(pid, "none") != "none":
                continue
            pointer_cost = _token_cost(page, "pointer")
            if pointer_cost <= budget_left:
                selected[pid] = "pointer"
                budget_left -= pointer_cost

    # Greedy upgrades.
    mode = policy_cfg.get("upgrade_mode")
    if mode != "none":
        upgrades: List[Tuple[float, int, str, str]] = []
        horizon = int(policy_cfg.get("horizon", 0))

        for page in pages:
            pid = str(page.get("page_id"))
            current = selected.get(pid, "none")
            next_rep = _next_rep(current)
            while next_rep is not None:
                delta_tokens = _token_cost(page, next_rep) - _token_cost(page, current)
                if delta_tokens <= 0:
                    current = next_rep
                    next_rep = _next_rep(current)
                    continue

                future_count = _demand_future_count(session, turn_index, pid, horizon) if mode == "oracle" else 0
                score = _calc_upgrade_score(
                    policy_cfg=policy_cfg,
                    page=page,
                    recency=float(recency_map.get(pid, 0.0)),
                    future_count=future_count,
                )
                ratio = score / float(delta_tokens)
                rep_idx = REP_INDEX.get(next_rep, 0)
                upgrades.append((ratio, pid, rep_idx, delta_tokens, next_rep))

                current = next_rep
                next_rep = _next_rep(current)

        # Sort by marginal utility/token descending; deterministic tie-break
        # by (page_id, rep_level) as specified in Appendix A.
        upgrades.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

        for _ratio, pid, _rep_idx, delta_tokens, target_rep in upgrades:
            current = selected.get(pid, "none")
            if REP_INDEX.get(target_rep, 0) <= REP_INDEX.get(current, 0):
                continue
            # Ensure upgrade is stepwise from current state.
            expected_next = _next_rep(current)
            if expected_next != target_rep:
                continue
            if delta_tokens <= budget_left:
                selected[pid] = target_rep
                budget_left -= delta_tokens

    used = max(int(budget), 0) - budget_left
    return selected, used, unmet_required


def _touch_recency(recency_map: Dict[str, float], demanded_page_ids: Iterable[str]) -> None:
    # deterministic decay + demand bump
    for pid in list(recency_map.keys()):
        recency_map[pid] = recency_map[pid] * 0.88
        if recency_map[pid] < 0.0001:
            recency_map[pid] = 0.0

    for pid in demanded_page_ids:
        recency_map[pid] = recency_map.get(pid, 0.0) + 1.0


def simulate_workload(
    workload: Dict[str, Any],
    policy_name: str,
    budget: int,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    policy_cfg = _build_policy_config(policy_name)
    workload_id = str(workload.get("workload_id", "unknown_workload"))
    sessions = workload.get("sessions", [])

    metrics = _init_metrics(workload_id, policy_name, budget)
    run_log: List[Dict[str, Any]] = []

    state_by_session: Dict[str, Dict[str, Any]] = {}
    for session in sessions:
        sid = str(session.get("session_id"))
        state_by_session[sid] = {
            "seen_tool_signatures": set(),
            "dirty_pages": set(),
            "after_compaction": False,
            "recency": {str(p.get("page_id")): 0.0 for p in session.get("pages", [])},
            "last_selected": {str(p.get("page_id")): "none" for p in session.get("pages", [])},
        }

    max_turns = max((len(s.get("turns", [])) for s in sessions), default=0)

    for global_turn in range(max_turns):
        active_sessions = [s for s in sessions if global_turn < len(s.get("turns", []))]
        active_count = max(len(active_sessions), 1)

        for session in active_sessions:
            sid = str(session.get("session_id"))
            turn = session.get("turns", [])[global_turn]
            page_map = {str(p.get("page_id")): p for p in session.get("pages", [])}
            session_state = state_by_session[sid]

            policy_scale = float(policy_cfg.get("multisession_budget_scale", 1.0))
            effective_budget = int(max(float(budget) * policy_scale / float(active_count), 1.0))

            selected, tokens_used, unmet_required = _select_representations(
                session=session,
                turn=turn,
                policy_cfg=policy_cfg,
                budget=effective_budget,
                recency_map=session_state["recency"],
                turn_index=global_turn,
            )

            metrics["turns"] += 1
            metrics["token_usage_total"] += tokens_used

            demands = turn.get("demands", [])
            demanded_ids = []
            for d in demands:
                if not isinstance(d, dict):
                    continue
                pid = str(d.get("page_id"))
                required = _coerce_rep(str(d.get("required_repr", "pointer")))
                page = page_map.get(pid)
                if page is None:
                    continue
                demanded_ids.append(pid)

                min_rep = _coerce_rep(str(page.get("min_repr", "pointer")))
                required = _max_rep(required, min_rep)

                metrics["demands"] += 1
                actual = selected.get(pid, "none")
                ptype = str(page.get("type", ""))
                pointer_resolves = bool(policy_cfg.get("pointer_resolves_evidence", True))

                if _rep_meets(actual, required):
                    # Retrieval-only baselines may keep pointer metadata but still require refetch
                    # for evidence payload reconstruction.
                    if ptype == "evidence" and actual == "pointer" and not pointer_resolves:
                        metrics["faults"]["refetch_fault"] += 1
                        metrics["tool_calls_total"] += 1
                        sig = str(page.get("tool_signature", ""))
                        if sig:
                            if sig in session_state["seen_tool_signatures"]:
                                metrics["faults"]["duplicate_tool_fault"] += 1
                            session_state["seen_tool_signatures"].add(sig)
                    else:
                        metrics["hits"] += 1
                else:
                    pin = str(page.get("pin_class", "none"))
                    if pin == "hard" or ptype in {"bootstrap_policy", "constraint"}:
                        metrics["faults"]["pinned_invariant_miss"] += 1
                    if ptype == "evidence":
                        metrics["faults"]["refetch_fault"] += 1
                        metrics["tool_calls_total"] += 1
                        sig = str(page.get("tool_signature", ""))
                        if sig:
                            if sig in session_state["seen_tool_signatures"]:
                                metrics["faults"]["duplicate_tool_fault"] += 1
                            session_state["seen_tool_signatures"].add(sig)

            # Post-compaction bootstrap check.
            if session_state["after_compaction"]:
                bootstrap_pages = [
                    p for p in session.get("pages", []) if str(p.get("type", "")) == "bootstrap_policy"
                ]
                for bp in bootstrap_pages:
                    pid = str(bp.get("page_id"))
                    required_boot = _max_rep(_coerce_rep(str(bp.get("min_repr", "structured"))), "structured")
                    actual = selected.get(pid, "none")
                    if not _rep_meets(actual, required_boot):
                        metrics["faults"]["post_compaction_bootstrap_fault"] += 1
                session_state["after_compaction"] = False

            # Silent recall visibility.
            recall = turn.get("recall")
            if isinstance(recall, dict):
                outcome = str(recall.get("outcome", "")).lower()
                results_count = int(recall.get("results_count", 0)) if str(recall.get("results_count", "0")).isdigit() else 0
                if results_count == 0 and outcome in {"denied", "backend_error"}:
                    metrics["faults"]["silent_recall_fault"] += 1

            # Dirty pages accumulate per turn.
            for pid in turn.get("dirty_pages", []):
                if isinstance(pid, str) and pid in page_map:
                    session_state["dirty_pages"].add(pid)

            lifecycle = turn.get("lifecycle", {}) if isinstance(turn.get("lifecycle", {}), dict) else {}
            compaction = bool(lifecycle.get("compaction", False))
            reset = bool(lifecycle.get("reset", False))

            # Handle lifecycle boundaries.
            if compaction:
                if session_state["dirty_pages"]:
                    if policy_cfg.get("writeback_compaction"):
                        metrics["writeback"]["commit_events"] += 1
                        metrics["writeback"]["committed_dirty_pages"] += len(session_state["dirty_pages"])
                        session_state["dirty_pages"].clear()
                    else:
                        metrics["faults"]["flush_miss_fault"] += 1
                        metrics["writeback"]["miss_events"] += 1
                        session_state["dirty_pages"].clear()
                session_state["after_compaction"] = True

            if reset:
                if session_state["dirty_pages"]:
                    if policy_cfg.get("writeback_reset"):
                        metrics["writeback"]["commit_events"] += 1
                        metrics["writeback"]["committed_dirty_pages"] += len(session_state["dirty_pages"])
                        session_state["dirty_pages"].clear()
                    else:
                        metrics["faults"]["flush_miss_fault"] += 1
                        metrics["writeback"]["miss_events"] += 1
                        session_state["dirty_pages"].clear()
                # Reset clears recency and selected representations.
                session_state["recency"] = {str(p.get("page_id")): 0.0 for p in session.get("pages", [])}
                session_state["last_selected"] = {str(p.get("page_id")): "none" for p in session.get("pages", [])}

            _touch_recency(session_state["recency"], demanded_ids)
            session_state["last_selected"] = selected

            run_log.append(
                {
                    "workload_id": workload_id,
                    "policy": policy_name,
                    "budget": budget,
                    "session_id": sid,
                    "global_turn": global_turn,
                    "event_id": _stable_id([
                        workload_id,
                        policy_name,
                        str(budget),
                        sid,
                        str(global_turn),
                    ]),
                    "ts": _iso(global_turn),
                    "tokens_used": tokens_used,
                    "effective_budget": effective_budget,
                    "unmet_required": unmet_required,
                    "selected": selected,
                    "lifecycle": lifecycle,
                }
            )

    total_faults = int(sum(int(v) for v in metrics["faults"].values()))
    # Policy-controllable faults exclude silent-recall (backend denials are
    # workload-inherent, not policy-controllable — paper Section 3).
    policy_controllable = total_faults - int(metrics["faults"].get("silent_recall_fault", 0))
    hits = int(metrics["hits"])
    turns = int(metrics["turns"])
    demands = int(metrics["demands"])

    metrics["total_faults"] = total_faults
    metrics["policy_controllable_faults"] = policy_controllable
    metrics["thrash_index"] = float(total_faults) / float(hits + 1)
    metrics["avg_tokens_per_turn"] = float(metrics["token_usage_total"]) / float(max(turns, 1))
    metrics["hit_rate"] = float(hits) / float(max(demands, 1))
    metrics["quality_proxy"] = max(0.0, 1.0 - (float(total_faults) / float(max(demands, 1))))

    return metrics, run_log


# ---------------------------
# IO and reporting
# ---------------------------


def write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")


def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def summarize_with_oracle_gap(results: List[Dict[str, Any]], oracle_policy: str = "oracle_h3") -> List[Dict[str, Any]]:
    index: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for row in results:
        key = (str(row.get("workload_id")), int(row.get("budget", 0)))
        if str(row.get("policy")) == oracle_policy:
            index[key] = row

    out = []
    for row in results:
        key = (str(row.get("workload_id")), int(row.get("budget", 0)))
        oracle = index.get(key)
        out_row = dict(row)
        if oracle is not None:
            out_row["oracle_faults"] = int(oracle.get("total_faults", 0))
            out_row["oracle_gap_faults"] = int(row.get("total_faults", 0)) - int(oracle.get("total_faults", 0))
            out_row["oracle_gap_thrash"] = float(row.get("thrash_index", 0.0)) - float(oracle.get("thrash_index", 0.0))
        else:
            out_row["oracle_faults"] = None
            out_row["oracle_gap_faults"] = None
            out_row["oracle_gap_thrash"] = None
        out.append(out_row)

    return out


def render_markdown_summary(rows: List[Dict[str, Any]]) -> str:
    header = [
        "workload_id",
        "budget",
        "policy",
        "total_faults",
        "duplicate_tool_fault",
        "flush_miss_fault",
        "pinned_invariant_miss",
        "thrash_index",
        "oracle_gap_faults",
    ]

    lines = []
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")

    for row in rows:
        faults = row.get("faults", {})
        vals = [
            str(row.get("workload_id")),
            str(row.get("budget")),
            str(row.get("policy")),
            str(row.get("total_faults")),
            str(faults.get("duplicate_tool_fault", 0)),
            str(faults.get("flush_miss_fault", 0)),
            str(faults.get("pinned_invariant_miss", 0)),
            f"{float(row.get('thrash_index', 0.0)):.4f}",
            str(row.get("oracle_gap_faults")),
        ]
        lines.append("| " + " | ".join(vals) + " |")

    return "\n".join(lines) + "\n"
