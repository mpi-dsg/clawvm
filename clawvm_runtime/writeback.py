# SPDX-License-Identifier: MIT
"""WritebackJournal — staged, validated, committed writeback protocol.

Three-phase lifecycle-aware transaction:
  1. Structured staging: updates are appended as constrained tuples.
  2. Deterministic validation: schema, provenance, scope, non-destructive checks.
  3. Scoped commit: validated updates applied via merge/append semantics.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set

from .types import (
    LifecycleBoundary,
    RejectionReason,
    WritebackStatus,
)


@dataclass
class WritebackEntry:
    """A single staged writeback update."""

    entry_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    field_name: str = ""
    op: str = "append"  # append | merge | set_with_version
    value: Any = None
    scope: str = "session"
    evidence_ref: Optional[str] = None
    page_id: Optional[str] = None
    status: WritebackStatus = WritebackStatus.STAGED
    reason_code: Optional[str] = None
    boundary: Optional[str] = None
    timestamp: str = field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "entry_id": self.entry_id,
            "field_name": self.field_name,
            "op": self.op,
            "scope": self.scope,
            "status": self.status.value,
            "timestamp": self.timestamp,
        }
        if self.value is not None:
            d["value"] = self.value
        if self.evidence_ref:
            d["evidence_ref"] = self.evidence_ref
        if self.page_id:
            d["page_id"] = self.page_id
        if self.reason_code:
            d["reason_code"] = self.reason_code
        if self.boundary:
            d["boundary"] = self.boundary
        return d


# ---------------------------------------------------------------------------
# Validation rules
# ---------------------------------------------------------------------------

ALLOWED_OPS = {"append", "merge", "set_with_version"}
ALLOWED_SCOPES = {"session", "project", "global"}

# Default schema: field_name -> allowed types (Python type names)
DEFAULT_SCHEMA: Dict[str, Set[str]] = {
    "preferences": {"dict", "list", "str"},
    "plan_state": {"dict", "str"},
    "decisions": {"list", "str"},
    "constraints": {"list", "str"},
    "evidence_refs": {"list", "str"},
    "notes": {"dict", "list", "str"},
}


def _validate_schema(entry: WritebackEntry, schema: Dict[str, Set[str]]) -> Optional[str]:
    if not entry.field_name:
        return RejectionReason.SCHEMA_MISMATCH.value
    if schema and entry.field_name not in schema:
        return RejectionReason.SCHEMA_MISMATCH.value
    if schema and entry.value is not None:
        allowed = schema.get(entry.field_name, set())
        if allowed and type(entry.value).__name__ not in allowed:
            return RejectionReason.SCHEMA_MISMATCH.value
    return None


def _validate_provenance(entry: WritebackEntry) -> Optional[str]:
    if entry.evidence_ref is None or entry.evidence_ref.strip() == "":
        return RejectionReason.PROVENANCE_MISSING.value
    return None


def _validate_scope(entry: WritebackEntry, allowed_scopes: Set[str]) -> Optional[str]:
    if entry.scope not in allowed_scopes:
        return RejectionReason.SCOPE_DENIED.value
    return None


def _validate_non_destructive(
    entry: WritebackEntry,
    committed_versions: Dict[str, int],
) -> Optional[str]:
    """Check non-destructive semantics (paper invariant 4).

    Append/merge are valid if they preserve prior committed entries.
    set_with_version is valid only when the staged version equals the last
    committed version v_k for the target key; otherwise rejected as
    DESTRUCTIVE_OP.
    """
    if entry.op not in ALLOWED_OPS:
        return RejectionReason.DESTRUCTIVE_OP.value
    if entry.op == "set_with_version":
        if entry.value is None:
            return RejectionReason.DESTRUCTIVE_OP.value
        # Version check: staged version must match last committed version.
        key = entry.field_name
        committed_v = committed_versions.get(key, 0)
        staged_v = entry.value.get("_version", 0) if isinstance(entry.value, dict) else 0
        if isinstance(staged_v, bool) or staged_v != committed_v:
            return RejectionReason.DESTRUCTIVE_OP.value
    return None


def _validate_policy_safety(
    entry: WritebackEntry,
    hard_pinned_pages: set,
) -> Optional[str]:
    """Check policy/safety constraints (paper invariant 5).

    Reject updates that would violate hard-pinned page constraints —
    e.g. overwriting or removing a hard-pinned page's content.
    """
    if entry.page_id and entry.page_id in hard_pinned_pages:
        if entry.op == "set_with_version":
            return RejectionReason.POLICY_DENIED.value
    return None


class WritebackJournal:
    """Manages the staged → validated → committed writeback lifecycle."""

    def __init__(
        self,
        session_id: str,
        schema: Optional[Dict[str, Set[str]]] = None,
        allowed_scopes: Optional[Set[str]] = None,
        require_provenance: bool = True,
        on_commit: Optional[Callable[[WritebackEntry], None]] = None,
        hard_pinned_pages: Optional[Set[str]] = None,
    ) -> None:
        self.session_id = session_id
        self.schema = schema if schema is not None else dict(DEFAULT_SCHEMA)
        self.allowed_scopes = allowed_scopes if allowed_scopes is not None else set(ALLOWED_SCOPES)
        self.require_provenance = require_provenance
        self.on_commit = on_commit
        self.hard_pinned_pages: Set[str] = hard_pinned_pages if hard_pinned_pages is not None else set()

        self._entries: Dict[str, WritebackEntry] = {}
        self._committed_versions: Dict[str, int] = {}
        self._commit_count: int = 0
        self._reject_count: int = 0
        self._rejections_by_reason: Dict[str, int] = {}

    # -- Phase 1: staging --

    def stage(
        self,
        field_name: str,
        op: str,
        value: Any,
        scope: str = "session",
        evidence_ref: Optional[str] = None,
        page_id: Optional[str] = None,
        boundary: Optional[str] = None,
    ) -> WritebackEntry:
        entry = WritebackEntry(
            field_name=field_name,
            op=op,
            value=value,
            scope=scope,
            evidence_ref=evidence_ref,
            page_id=page_id,
            boundary=boundary,
        )
        self._entries[entry.entry_id] = entry
        return entry

    def _reject_entry(self, entry: WritebackEntry, reason: str) -> WritebackEntry:
        entry.status = WritebackStatus.REJECTED
        entry.reason_code = reason
        self._reject_count += 1
        self._rejections_by_reason[reason] = self._rejections_by_reason.get(reason, 0) + 1
        return entry

    # -- Phase 2: validation --

    def validate(self, entry_id: str) -> WritebackEntry:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KeyError(f"No entry with id {entry_id}")
        if entry.status != WritebackStatus.STAGED:
            return entry

        # Run all five validation invariants (Section 3 of the paper):
        # (1) schema, (2) provenance, (3) scope,
        # (4) non-destructive, (5) policy/safety.
        checks = [
            _validate_schema(entry, self.schema),
            _validate_non_destructive(entry, self._committed_versions),
        ]
        if self.require_provenance:
            checks.append(_validate_provenance(entry))
        checks.append(_validate_scope(entry, self.allowed_scopes))
        checks.append(_validate_policy_safety(entry, self.hard_pinned_pages))

        for reason in checks:
            if reason is not None:
                return self._reject_entry(entry, reason)

        entry.status = WritebackStatus.VALIDATED
        return entry

    def validate_all_staged(self) -> List[WritebackEntry]:
        results = []
        for eid, entry in list(self._entries.items()):
            if entry.status == WritebackStatus.STAGED:
                results.append(self.validate(eid))
        return results

    # -- Phase 3: commit --

    def commit(self, entry_id: str) -> WritebackEntry:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KeyError(f"No entry with id {entry_id}")
        if entry.status != WritebackStatus.VALIDATED:
            return entry

        # Re-check version and hard-pin invariants at commit time to prevent
        # validation-to-commit races in batch commits or after pin changes.
        for reason in (
            _validate_non_destructive(entry, self._committed_versions),
            _validate_policy_safety(entry, self.hard_pinned_pages),
        ):
            if reason is not None:
                return self._reject_entry(entry, reason)

        entry.status = WritebackStatus.COMMITTED
        self._commit_count += 1

        # Track committed version for non-destructiveness checks (v_k).
        key = entry.field_name
        self._committed_versions[key] = self._committed_versions.get(key, 0) + 1

        if self.on_commit is not None:
            self.on_commit(entry)

        return entry

    def commit_all_validated(self) -> List[WritebackEntry]:
        committed = []
        for eid, entry in list(self._entries.items()):
            if entry.status == WritebackStatus.VALIDATED:
                result = self.commit(eid)
                if result.status == WritebackStatus.COMMITTED:
                    committed.append(result)
        return committed

    # -- Lifecycle boundary helpers --

    def flush_at_boundary(
        self,
        boundary: LifecycleBoundary,
        dirty_page_ids: Set[str],
        page_contents: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, List[WritebackEntry]]:
        """Stage, validate, and commit writeback for dirty pages at a lifecycle boundary.

        Returns dict with keys "committed" and "rejected".
        """
        committed: List[WritebackEntry] = []
        rejected: List[WritebackEntry] = []

        for pid in dirty_page_ids:
            content = (page_contents or {}).get(pid, {"page_id": pid})
            entry = self.stage(
                field_name="notes",
                op="append",
                value=content,
                scope="session",
                evidence_ref=f"page:{pid}",
                page_id=pid,
                boundary=boundary.value,
            )
            result = self.validate(entry.entry_id)
            if result.status == WritebackStatus.VALIDATED:
                commit_result = self.commit(entry.entry_id)
                if commit_result.status == WritebackStatus.COMMITTED:
                    committed.append(commit_result)
                else:
                    rejected.append(commit_result)
            else:
                rejected.append(result)

        return {"committed": committed, "rejected": rejected}

    # -- Metrics --

    @property
    def commit_count(self) -> int:
        return self._commit_count

    @property
    def reject_count(self) -> int:
        return self._reject_count

    @property
    def rejections_by_reason(self) -> Dict[str, int]:
        return dict(self._rejections_by_reason)

    @property
    def staged_entries(self) -> List[WritebackEntry]:
        return [e for e in self._entries.values() if e.status == WritebackStatus.STAGED]

    def summary(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "total_entries": len(self._entries),
            "commit_count": self._commit_count,
            "reject_count": self._reject_count,
            "rejections_by_reason": dict(self._rejections_by_reason),
            "staged": len(self.staged_entries),
            "by_status": {
                s.value: len([e for e in self._entries.values() if e.status == s])
                for s in WritebackStatus
            },
        }
