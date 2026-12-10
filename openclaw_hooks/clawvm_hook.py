#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""ClawVM hook handler for OpenClaw/Claude Code.

Reads hook event JSON from stdin, maintains ClawVM state, and writes
decision/feedback JSON to stdout. Designed to be registered in
.claude/settings.json as a command hook.

Hook events handled:
  SessionStart          → Initialize or restore ClawVM engine state.
  SessionStart(compact) → Re-establish bootstrap pages after compaction.
  PreCompact            → Flush dirty pages before compaction.
  PreToolUse            → Track tool signatures for duplicate detection.
  PostToolUse           → Update evidence pages with tool results.
  Stop                  → Persist ClawVM state snapshot.
  SessionEnd            → Final state dump and trace flush.

State is persisted to a JSONL trace file and a JSON snapshot per session
under the project's .claude/clawvm/ directory.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# Add parent to path so clawvm_runtime is importable.
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from clawvm_runtime.engine import ClawVMEngine
from clawvm_runtime.selector import CLAWVM_POLICY, Demand, PolicyConfig
from clawvm_runtime.types import Page, PageType, PinClass, tool_signature


# ---------------------------------------------------------------------------
# Named policies (mirrors generate_runtime_traces.POLICIES)
# ---------------------------------------------------------------------------

NAMED_POLICIES = {
    "retrieval_only": PolicyConfig(
        name="retrieval_only",
        auto_pin_hard=False, prefetch_pointer=False,
        writeback_compaction=False, writeback_reset=False,
        upgrade_mode="none", pointer_resolves_evidence=False,
        multisession_budget_scale=0.78,
    ),
    "compaction_hybrid": PolicyConfig(
        name="compaction_hybrid",
        auto_pin_hard=False, prefetch_pointer=True,
        writeback_compaction=True, writeback_reset=False,
        upgrade_mode="recency", pointer_resolves_evidence=True,
        multisession_budget_scale=0.85,
    ),
    "clawvm": CLAWVM_POLICY,
}


def _load_policy(project_dir: str) -> PolicyConfig:
    """Load policy from .claude/clawvm/policy.json, default to CLAWVM_POLICY."""
    config_path = Path(project_dir) / ".claude" / "clawvm" / "policy.json"
    if config_path.exists():
        try:
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            name = cfg.get("policy", "clawvm")
            if name in NAMED_POLICIES:
                return NAMED_POLICIES[name]
        except (json.JSONDecodeError, OSError):
            pass
    return CLAWVM_POLICY


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------

def _state_dir(project_dir: str) -> Path:
    d = Path(project_dir) / ".claude" / "clawvm"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _trace_path(state_dir: Path, session_id: str) -> Path:
    return state_dir / f"{session_id}.trace.jsonl"


def _snapshot_path(state_dir: Path, session_id: str) -> Path:
    return state_dir / f"{session_id}.snapshot.json"


def _runtime_state_path(state_dir: Path, session_id: str) -> Path:
    return state_dir / f"{session_id}.state.json"


def _load_runtime_state(state_path: Path) -> Dict[str, Any]:
    """Load persisted runtime state (tool sigs, dirty pages, turn index)."""
    if state_path.exists():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"seen_tool_signatures": [], "dirty_pages": [], "turn_index": 0, "after_compaction": False}


def _save_runtime_state(engine: ClawVMEngine, state_path: Path) -> None:
    """Persist full runtime state between hook invocations.

    Includes the page table so evidence/preference pages created during
    previous invocations survive reload.
    """
    pages = []
    for pid, entry in engine.page_table.entries.items():
        pages.append(entry.page.to_dict())

    state = {
        "seen_tool_signatures": sorted(engine.page_table.seen_tool_signatures),
        "dirty_pages": sorted(engine.page_table.dirty_pages),
        "turn_index": engine._turn_index,
        "after_compaction": engine.page_table.after_compaction,
        "pages": pages,
    }
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


_DEFAULT_PAGES = [
    Page(
        page_id="bootstrap_policy",
        type=PageType.BOOTSTRAP_POLICY,
        pin_class=PinClass.HARD,
        min_repr="structured",
        tokens={"pointer": 8, "structured": 30, "compressed": 60, "full": 120},
        base_utility=9.0,
        recompute_cost=1.0,
    ),
    Page(
        page_id="active_plan",
        type=PageType.PLAN,
        pin_class=PinClass.SOFT,
        min_repr="structured",
        tokens={"pointer": 8, "structured": 28, "compressed": 50, "full": 90},
        base_utility=6.0,
        recompute_cost=4.0,
    ),
]


def _load_or_create_engine(
    session_id: str,
    project_dir: str,
    budget: int = 300,
) -> ClawVMEngine:
    """Load engine state from persisted state or create fresh.

    Restores the full page table (including evidence/preference pages
    created in previous invocations) from the persisted state file.
    Falls back to default bootstrap pages on first run.
    """
    sd = _state_dir(project_dir)
    policy = _load_policy(project_dir)

    engine = ClawVMEngine(
        session_id=session_id,
        policy=policy,
        budget=budget,
        trace_id=f"{policy.name}_{session_id}",
        log_path=_trace_path(sd, session_id),
    )

    # Restore persisted state.
    state_path = _runtime_state_path(sd, session_id)
    state = _load_runtime_state(state_path)

    # Restore page table: use persisted pages if available, else defaults.
    persisted_pages = state.get("pages")
    if persisted_pages and isinstance(persisted_pages, list) and len(persisted_pages) > 0:
        for pd in persisted_pages:
            engine.register_page(Page.from_dict(pd))
    else:
        engine.register_pages(_DEFAULT_PAGES)

    for sig in state.get("seen_tool_signatures", []):
        engine.page_table._seen_tool_signatures.add(sig)
    for pid in state.get("dirty_pages", []):
        engine.page_table.mark_dirty(pid)
    engine._turn_index = state.get("turn_index", 0)
    if state.get("after_compaction", False):
        engine.page_table._after_compaction = True

    return engine


def _save_snapshot(engine: ClawVMEngine, project_dir: str) -> None:
    sd = _state_dir(project_dir)
    snap = _snapshot_path(sd, engine.session_id)
    snap.write_text(json.dumps(engine.summary(), indent=2) + "\n", encoding="utf-8")
    _save_runtime_state(engine, _runtime_state_path(sd, engine.session_id))


def _get_engine(session_id: str, project_dir: str) -> ClawVMEngine:
    """Load engine (always from disk state since each hook is a fresh process)."""
    return _load_or_create_engine(session_id, project_dir)


# ---------------------------------------------------------------------------
# Hook handlers
# ---------------------------------------------------------------------------

def handle_session_start(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")
    source = data.get("source", "startup")

    engine = _get_engine(session_id, project_dir)

    if source == "compact":
        # Post-compaction: mark compaction happened, next process_turn will check bootstrap.
        engine.page_table.handle_compaction()
        engine.trace.log_lifecycle("compaction_finalize", engine._turn_index)
        _save_snapshot(engine, project_dir)
        return {"systemMessage": "[ClawVM] Post-compaction bootstrap re-establishment triggered."}

    engine.trace.log_lifecycle("session_start", 0, {"source": source})
    _save_snapshot(engine, project_dir)
    return {}


def handle_pre_compact(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")

    engine = _get_engine(session_id, project_dir)
    dirty = engine.page_table.dirty_pages

    if dirty and engine.policy.writeback_compaction:
        from clawvm_runtime.types import LifecycleBoundary
        wb_result = engine.writeback_journal.flush_at_boundary(
            boundary=LifecycleBoundary.COMPACTION,
            dirty_page_ids=dirty,
        )
        for entry in wb_result["committed"]:
            engine.trace.log_writeback(entry)
            if entry.page_id:
                engine.page_table.clear_dirty(entry.page_id, "compaction")
        for entry in wb_result["rejected"]:
            engine.trace.log_writeback(entry)
        engine.trace.log_lifecycle("pre_compaction_flush", engine._turn_index, {
            "committed": len(wb_result["committed"]),
            "rejected": len(wb_result["rejected"]),
        })

    _save_snapshot(engine, project_dir)
    return {}


def handle_pre_tool_use(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")
    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input", {})

    engine = _get_engine(session_id, project_dir)

    # Compute tool signature.
    sig = tool_signature(tool_name, tool_input)
    is_dup = engine.page_table.record_tool_signature(sig)

    engine.trace.log_tool_call(
        turn_index=engine._turn_index,
        tool_name=tool_name,
        signature_hash=sig,
        is_duplicate=is_dup,
    )

    if is_dup:
        # Log duplicate-tool fault but allow execution.
        from clawvm_runtime.fault_observer import FaultEvent
        from clawvm_runtime.types import FaultType
        fault = FaultEvent(
            fault_type=FaultType.DUPLICATE_TOOL,
            session_id=session_id,
            turn_index=engine._turn_index,
            detail=f"duplicate tool: {tool_name} sig={sig[:16]}...",
        )
        engine.fault_observer._faults.append(fault)
        engine.fault_observer._counts[FaultType.DUPLICATE_TOOL.value] += 1
        engine.trace.log_fault(fault)
        _save_snapshot(engine, project_dir)
        return {"additionalContext": f"[ClawVM] Note: This tool call ({tool_name}) duplicates a previous call with identical arguments."}

    _save_snapshot(engine, project_dir)
    return {}


def handle_post_tool_use(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")
    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input", {})

    engine = _get_engine(session_id, project_dir)

    # Register evidence page for substantive tool results.
    sig = tool_signature(tool_name, tool_input)
    page_id = f"evidence_{sig[:12]}"

    if engine.page_table.get_page(page_id) is None:
        engine.register_page(Page(
            page_id=page_id,
            type=PageType.EVIDENCE,
            pin_class=PinClass.SOFT,
            min_repr="pointer",
            tokens={"pointer": 6, "structured": 20, "compressed": 50, "full": 150},
            base_utility=5.0,
            recompute_cost=8.0,
            tool_signature=sig,
        ))

    # Mark plan as dirty (tool use often modifies plan state).
    engine.page_table.mark_dirty("active_plan")

    _save_snapshot(engine, project_dir)
    return {}


def handle_stop(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")

    engine = _get_engine(session_id, project_dir)
    _save_snapshot(engine, project_dir)
    return {}


def handle_session_end(data: Dict[str, Any]) -> Dict[str, Any]:
    session_id = data.get("session_id", "unknown")
    project_dir = data.get("cwd", ".")
    reason = data.get("reason", "")

    engine = _get_engine(session_id, project_dir)

    # If ending via clear/reset, flush dirty pages.
    if reason in ("clear", "logout"):
        dirty = engine.page_table.dirty_pages
        if dirty and engine.policy.writeback_reset:
            from clawvm_runtime.types import LifecycleBoundary
            wb_result = engine.writeback_journal.flush_at_boundary(
                boundary=LifecycleBoundary.RESET,
                dirty_page_ids=dirty,
            )
            for entry in wb_result["committed"]:
                engine.trace.log_writeback(entry)
                if entry.page_id:
                    engine.page_table.clear_dirty(entry.page_id, "reset")
            for entry in wb_result["rejected"]:
                engine.trace.log_writeback(entry)

    engine.trace.log_lifecycle("session_end", engine._turn_index, {"reason": reason})
    _save_snapshot(engine, project_dir)

    # State is persisted to disk; no in-process cache to clean.
    return {}


# ---------------------------------------------------------------------------
# Main dispatcher
# ---------------------------------------------------------------------------

HANDLERS = {
    "SessionStart": handle_session_start,
    "PreCompact": handle_pre_compact,
    "PreToolUse": handle_pre_tool_use,
    "PostToolUse": handle_post_tool_use,
    "Stop": handle_stop,
    "SessionEnd": handle_session_end,
}


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, EOFError):
        sys.exit(0)

    event = data.get("hook_event_name", "")
    handler = HANDLERS.get(event)

    if handler is None:
        sys.exit(0)

    try:
        result = handler(data)
        if result:
            json.dump(result, sys.stdout)
        sys.exit(0)
    except Exception as e:
        print(f"ClawVM hook error: {e}", file=sys.stderr)
        sys.exit(0)  # Non-blocking: don't break the agent.


if __name__ == "__main__":
    main()
