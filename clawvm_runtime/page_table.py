# SPDX-License-Identifier: MIT
"""SessionPageTable — per-session metadata for typed pages.

Tracks page state, dirty flags, recency, selected representations,
and seen tool signatures across the session lifecycle.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set

from .types import Page, PageType, PinClass, coerce_rep


RECENCY_DECAY = 0.88
RECENCY_FLOOR = 0.0001


@dataclass
class PageEntry:
    """Runtime state for a single page within a session."""

    page: Page
    current_repr: str = "none"
    recency: float = 0.0
    dirty: bool = False
    last_commit_boundary: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = self.page.to_dict()
        d["current_repr"] = self.current_repr
        d["recency"] = round(self.recency, 6)
        d["dirty"] = self.dirty
        if self.last_commit_boundary:
            d["last_commit_boundary"] = self.last_commit_boundary
        return d


class SessionPageTable:
    """Per-session page table tracking page metadata, dirty state, and recency."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self._entries: Dict[str, PageEntry] = {}
        self._seen_tool_signatures: Set[str] = set()
        self._after_compaction: bool = False

    # -- Page management --

    def add_page(self, page: Page) -> None:
        self._entries[page.page_id] = PageEntry(page=page)

    def remove_page(self, page_id: str) -> Optional[Page]:
        entry = self._entries.pop(page_id, None)
        return entry.page if entry else None

    def get_page(self, page_id: str) -> Optional[Page]:
        entry = self._entries.get(page_id)
        return entry.page if entry else None

    def get_entry(self, page_id: str) -> Optional[PageEntry]:
        return self._entries.get(page_id)

    @property
    def pages(self) -> List[Page]:
        return [e.page for e in self._entries.values()]

    @property
    def page_ids(self) -> List[str]:
        return list(self._entries.keys())

    @property
    def entries(self) -> Dict[str, PageEntry]:
        return dict(self._entries)

    # -- Dirty state --

    @property
    def dirty_pages(self) -> Set[str]:
        return {pid for pid, e in self._entries.items() if e.dirty}

    def mark_dirty(self, page_id: str) -> None:
        entry = self._entries.get(page_id)
        if entry:
            entry.dirty = True

    def mark_dirty_many(self, page_ids: Iterable[str]) -> None:
        for pid in page_ids:
            self.mark_dirty(pid)

    def clear_dirty(self, page_id: str, boundary: str = "") -> None:
        entry = self._entries.get(page_id)
        if entry:
            entry.dirty = False
            if boundary:
                entry.last_commit_boundary = boundary

    def clear_all_dirty(self, boundary: str = "") -> int:
        count = 0
        for pid, entry in self._entries.items():
            if entry.dirty:
                entry.dirty = False
                if boundary:
                    entry.last_commit_boundary = boundary
                count += 1
        return count

    # -- Recency --

    def recency_map(self) -> Dict[str, float]:
        return {pid: e.recency for pid, e in self._entries.items()}

    def touch_recency(self, demanded_ids: Iterable[str]) -> None:
        for entry in self._entries.values():
            entry.recency *= RECENCY_DECAY
            if entry.recency < RECENCY_FLOOR:
                entry.recency = 0.0
        for pid in demanded_ids:
            entry = self._entries.get(pid)
            if entry:
                entry.recency += 1.0

    # -- Selected representations --

    def update_selected(self, selected: Dict[str, str]) -> None:
        for pid, rep in selected.items():
            entry = self._entries.get(pid)
            if entry:
                entry.current_repr = coerce_rep(rep)

    # -- Tool signatures --

    @property
    def seen_tool_signatures(self) -> Set[str]:
        return set(self._seen_tool_signatures)

    def record_tool_signature(self, sig: str) -> bool:
        """Record a tool signature. Returns True if it was already seen (duplicate)."""
        is_dup = sig in self._seen_tool_signatures
        self._seen_tool_signatures.add(sig)
        return is_dup

    # -- Lifecycle --

    @property
    def after_compaction(self) -> bool:
        return self._after_compaction

    def handle_compaction(self) -> None:
        self._after_compaction = True

    def acknowledge_compaction(self) -> None:
        self._after_compaction = False

    def handle_reset(self) -> None:
        for entry in self._entries.values():
            entry.recency = 0.0
            entry.current_repr = "none"
        self._after_compaction = False

    # -- Bootstrap pages --

    def bootstrap_pages(self) -> List[Page]:
        return [
            e.page for e in self._entries.values()
            if e.page.type == PageType.BOOTSTRAP_POLICY
        ]

    def hard_pinned_pages(self) -> List[Page]:
        return [
            e.page for e in self._entries.values()
            if e.page.pin_class == PinClass.HARD
        ]

    # -- Serialization --

    def snapshot(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "page_count": len(self._entries),
            "dirty_count": len(self.dirty_pages),
            "after_compaction": self._after_compaction,
            "seen_tool_signatures_count": len(self._seen_tool_signatures),
            "entries": {pid: e.to_dict() for pid, e in self._entries.items()},
        }
