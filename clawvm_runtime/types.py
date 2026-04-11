# SPDX-License-Identifier: MIT
"""Shared types, constants, and representation utilities for ClawVM."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


# ---------------------------------------------------------------------------
# Representation levels (ordered from lowest to highest fidelity)
# ---------------------------------------------------------------------------

REPRESENTATIONS = ("none", "pointer", "structured", "compressed", "full")
REP_INDEX: Dict[str, int] = {name: idx for idx, name in enumerate(REPRESENTATIONS)}


def coerce_rep(rep: str) -> str:
    return rep if rep in REP_INDEX else "none"


def rep_meets(selected: str, required: str) -> bool:
    return REP_INDEX.get(coerce_rep(selected), 0) >= REP_INDEX.get(coerce_rep(required), 0)


def max_rep(a: str, b: str) -> str:
    return a if REP_INDEX.get(coerce_rep(a), 0) >= REP_INDEX.get(coerce_rep(b), 0) else b


def next_rep(rep: str) -> Optional[str]:
    idx = REP_INDEX.get(coerce_rep(rep), 0)
    if idx + 1 >= len(REPRESENTATIONS):
        return None
    return REPRESENTATIONS[idx + 1]


# ---------------------------------------------------------------------------
# Page types
# ---------------------------------------------------------------------------

class PageType(str, Enum):
    BOOTSTRAP_POLICY = "bootstrap_policy"
    CONSTRAINT = "constraint"
    PLAN = "plan"
    PREFERENCE = "preference"
    EVIDENCE = "evidence"
    CONVERSATION_SEGMENT = "conversation_segment"


class PinClass(str, Enum):
    HARD = "hard"
    SOFT = "soft"
    NONE = "none"


# ---------------------------------------------------------------------------
# Fault types
# ---------------------------------------------------------------------------

class FaultType(str, Enum):
    REFETCH = "refetch_fault"
    DUPLICATE_TOOL = "duplicate_tool_fault"
    PINNED_INVARIANT_MISS = "pinned_invariant_miss"
    POST_COMPACTION_BOOTSTRAP = "post_compaction_bootstrap_fault"
    SILENT_RECALL = "silent_recall_fault"
    FLUSH_MISS = "flush_miss_fault"


# ---------------------------------------------------------------------------
# Writeback
# ---------------------------------------------------------------------------

class WritebackStatus(str, Enum):
    STAGED = "staged"
    VALIDATED = "validated"
    REJECTED = "rejected"
    COMMITTED = "committed"


class RejectionReason(str, Enum):
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    SCOPE_DENIED = "SCOPE_DENIED"
    PROVENANCE_MISSING = "PROVENANCE_MISSING"
    DESTRUCTIVE_OP = "DESTRUCTIVE_OP"
    POLICY_DENIED = "POLICY_DENIED"


# ---------------------------------------------------------------------------
# Lifecycle boundary types
# ---------------------------------------------------------------------------

class LifecycleBoundary(str, Enum):
    COMPACTION = "compaction"
    RESET = "reset"
    EVICTION = "eviction"
    EXPLICIT_SAVE = "explicit_save"


# ---------------------------------------------------------------------------
# Page dataclass
# ---------------------------------------------------------------------------

@dataclass
class Page:
    page_id: str
    type: PageType
    pin_class: PinClass = PinClass.NONE
    min_repr: str = "pointer"
    tokens: Dict[str, int] = field(default_factory=lambda: {
        "pointer": 8, "structured": 28, "compressed": 52, "full": 96
    })
    base_utility: float = 1.0
    recompute_cost: float = 1.0
    tool_signature: Optional[str] = None
    scope: str = "session"
    provenance: Optional[str] = None
    content: Dict[str, Any] = field(default_factory=dict)

    def token_cost(self, rep: str) -> int:
        if rep == "none":
            return 0
        raw = self.tokens.get(rep, 0)
        return max(int(raw), 0)

    def priority_key(self) -> tuple:
        pin_rank = 2 if self.pin_class == PinClass.HARD else (1 if self.pin_class == PinClass.SOFT else 0)
        type_rank = 2 if self.type == PageType.BOOTSTRAP_POLICY else (1 if self.type == PageType.CONSTRAINT else 0)
        return (pin_rank, type_rank, int(self.base_utility * 1000))

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "page_id": self.page_id,
            "type": self.type.value,
            "pin_class": self.pin_class.value,
            "min_repr": self.min_repr,
            "tokens": dict(self.tokens),
            "base_utility": self.base_utility,
            "recompute_cost": self.recompute_cost,
            "scope": self.scope,
        }
        if self.tool_signature:
            d["tool_signature"] = self.tool_signature
        if self.provenance:
            d["provenance"] = self.provenance
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Page":
        return cls(
            page_id=str(d["page_id"]),
            type=PageType(d.get("type", "evidence")),
            pin_class=PinClass(d.get("pin_class", "none")),
            min_repr=d.get("min_repr", "pointer"),
            tokens=d.get("tokens", {"pointer": 8, "structured": 28, "compressed": 52, "full": 96}),
            base_utility=float(d.get("base_utility", 1.0)),
            recompute_cost=float(d.get("recompute_cost", 1.0)),
            tool_signature=d.get("tool_signature"),
            scope=d.get("scope", "session"),
            provenance=d.get("provenance"),
            content=d.get("content", {}),
        )


# ---------------------------------------------------------------------------
# Tool signature hashing
# ---------------------------------------------------------------------------

def tool_signature(name: str, args: Any) -> str:
    args_json = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(f"{name}|{args_json}".encode("utf-8")).hexdigest()
