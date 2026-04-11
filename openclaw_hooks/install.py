#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Install ClawVM hooks into a Claude Code / OpenClaw project.

Usage:
    python3 install.py [project_dir]

Merges ClawVM hook configuration into the project's .claude/settings.json,
resolving the hook script path to an absolute path. Non-destructive: existing
hooks are preserved and ClawVM hooks are appended.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def install(project_dir: Path) -> None:
    hook_dir = Path(__file__).resolve().parent
    template_path = hook_dir / "settings.json"

    if not template_path.exists():
        print(f"Error: {template_path} not found.", file=sys.stderr)
        sys.exit(1)

    template = json.loads(template_path.read_text(encoding="utf-8"))
    hook_path = str(hook_dir)

    # Resolve __HOOK_PATH__ in all command strings.
    def resolve_paths(obj):
        if isinstance(obj, str):
            return obj.replace("__HOOK_PATH__", hook_path)
        if isinstance(obj, dict):
            return {k: resolve_paths(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [resolve_paths(item) for item in obj]
        return obj

    resolved_hooks = resolve_paths(template.get("hooks", {}))

    # Load or create project settings.
    settings_dir = project_dir / ".claude"
    settings_dir.mkdir(parents=True, exist_ok=True)
    settings_path = settings_dir / "settings.local.json"

    existing = {}
    if settings_path.exists():
        try:
            existing = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    # Merge hooks: append ClawVM hooks to each event.
    existing_hooks = existing.get("hooks", {})
    for event, hook_groups in resolved_hooks.items():
        if event not in existing_hooks:
            existing_hooks[event] = []
        # Check if ClawVM hook already installed.
        clawvm_installed = any(
            "clawvm_hook.py" in json.dumps(g)
            for g in existing_hooks[event]
        )
        if not clawvm_installed:
            existing_hooks[event].extend(hook_groups)

    existing["hooks"] = existing_hooks
    settings_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    print(f"ClawVM hooks installed to {settings_path}")
    print(f"Hook script: {hook_path}/clawvm_hook.py")
    print(f"State dir: {project_dir}/.claude/clawvm/")


def main() -> None:
    project_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    if not project_dir.is_dir():
        print(f"Error: {project_dir} is not a directory.", file=sys.stderr)
        sys.exit(1)
    install(project_dir)


if __name__ == "__main__":
    main()
