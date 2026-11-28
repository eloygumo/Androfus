"""Script Runner — Safe maintenance & diagnostic bash script presets + runner."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Callable

from androfus.core.disks import system_env


@dataclass(frozen=True)
class ScriptPreset:
    id: str
    title: str
    description: str
    code: str


SCRIPT_PRESETS: tuple[ScriptPreset, ...] = (
    ScriptPreset(
        id="usb-overview",
        title="Full Disk & USB Overview",
        description="Display block devices, filesystems, and connected USB hardware.",
        code="lsblk -o NAME,SIZE,TRAN,RM,FSTYPE,LABEL,MOUNTPOINTS\necho '---'\nlsusb 2>/dev/null || true\n",
    ),
    ScriptPreset(
        id="sync-eject",
        title="Sync Kernel Caches Before Ejecting USB",
        description="Flush pending kernel write caches to disk.",
        code="sync\necho 'Disk caches synced successfully.'\n",
    ),
    ScriptPreset(
        id="grub-check",
        title="Verify GRUB2 Modules (UEFI & BIOS)",
        description="Inspect available /usr/lib/grub targets for MultiBoot.",
        code="ls -ld /usr/lib/grub/x86_64-efi /usr/lib/grub/i386-pc 2>&1 || true\n",
    ),
)


def run_script(
    script_text: str,
    on_line: Callable[[str], None] | None = None,
    timeout: int = 30,
) -> tuple[int, str]:
    """Execute a shell script safely as the current non-root user and stream output."""
    if not script_text.strip():
        return 0, ""
    proc = subprocess.Popen(
        ["/bin/bash", "-c", script_text],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=system_env(),
    )
    collected: list[str] = []
    with proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            stripped = line.rstrip("\n")
            collected.append(stripped)
            if on_line:
                on_line(stripped)
        code = proc.wait(timeout=timeout)
    return code, "\n".join(collected)
