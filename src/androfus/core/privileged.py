"""Polkit (`pkexec`) bridge to invoke `androfus-helper` with streaming JSON progress."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any, Callable

EventCallback = Callable[[dict[str, Any]], None]

INSTALLED_HELPER_PATHS = (
    "/usr/libexec/androfus-helper",
    "/usr/lib/androfus/androfus-helper",
)


def resolve_helper_command() -> list[str]:
    """Find the privileged helper binary (installed via .deb or running from source)."""
    for candidate in INSTALLED_HELPER_PATHS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return [candidate]
    in_path = shutil.which("androfus-helper")
    if in_path:
        return [in_path]
    # Development fallback: run module directly with current python interpreter
    return [sys.executable, "-m", "androfus.helper"]


def run_privileged_helper(
    subcommand_args: list[str],
    on_event: EventCallback | None = None,
    use_pkexec: bool = True,
) -> tuple[int, dict[str, Any] | None, str]:
    """Execute `androfus-helper` via `pkexec` (unless already root or dry-run)."""
    helper_cmd = resolve_helper_command()
    is_dry_run = "--dry-run" in subcommand_args
    needs_elevation = use_pkexec and os.geteuid() != 0 and not is_dry_run

    cmd: list[str] = []
    if needs_elevation:
        pkexec = shutil.which("pkexec")
        if not pkexec:
            return 127, None, "No se encontró 'pkexec' (instala polkitd)."
        cmd.append(pkexec)
    cmd.extend(helper_cmd)
    cmd.extend(subcommand_args)

    env = os.environ.copy()
    if helper_cmd[0] == sys.executable:
        src_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_dir}:{existing}" if existing else src_dir

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=env,
    )

    last_result: dict[str, Any] | None = None
    raw_lines: list[str] = []

    assert proc.stdout is not None
    for line in proc.stdout:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
            if isinstance(event, dict):
                if event.get("type") == "result":
                    last_result = event
                if on_event:
                    on_event(event)
                continue
        except json.JSONDecodeError:
            pass
        raw_lines.append(stripped)
        if on_event:
            on_event({"type": "log", "message": stripped})

    stderr_text = proc.stderr.read().strip() if proc.stderr else ""
    code = proc.wait()
    if code == 126:
        return code, None, "Autorización cancelada por el usuario (Polkit)."
    if code != 0 and not stderr_text and last_result and last_result.get("error"):
        stderr_text = str(last_result["error"])
    return code, last_result, stderr_text or "\n".join(raw_lines)
