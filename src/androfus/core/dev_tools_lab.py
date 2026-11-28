"""Developer Tools Lab: MTP device access (gio/mtp-detect) & udev rules/permissions inspector."""

from __future__ import annotations

import grp
import os
import pwd
import re
import shutil
import subprocess

from androfus.core.disks import system_env


def list_mtp_mounts() -> list[dict[str, str]]:
    """Detect mounted MTP devices using `gio mount -l`."""
    gio = shutil.which("gio", path=system_env()["PATH"])
    if not gio:
        return []
    proc = subprocess.run([gio, "mount", "-l"], capture_output=True, text=True, env=system_env(), timeout=10)
    mounts: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        if "mtp://" in line.lower():
            m = re.search(r"(mtp://[^\s]+)", line)
            if m:
                mounts.append({"name": line.strip(), "uri": m.group(1)})
    return mounts


def list_mtp_directory(mtp_uri: str) -> tuple[bool, str]:
    gio = shutil.which("gio", path=system_env()["PATH"])
    if not gio:
        return False, "Missing 'gio' (libglib2.0-bin)."
    proc = subprocess.run([gio, "list", mtp_uri], capture_output=True, text=True, env=system_env(), timeout=15)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


def copy_from_mtp(mtp_file_uri: str, dest_dir: str) -> tuple[bool, str]:
    gio = shutil.which("gio", path=system_env()["PATH"])
    if not gio:
        return False, "Missing 'gio'."
    os.makedirs(dest_dir, exist_ok=True)
    proc = subprocess.run([gio, "copy", mtp_file_uri, dest_dir], capture_output=True, text=True, env=system_env(), timeout=120)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or f"Copied to {dest_dir}"


def inspect_udev_rules_and_groups() -> dict[str, object]:
    """Inspect user hardware groups and `/etc/udev/rules.d/` USB rules."""
    user = pwd.getpwuid(os.getuid()).pw_name
    groups: dict[str, bool] = {}
    for gname in ("dialout", "plugdev", "disk", "kvm"):
        try:
            g = grp.getgrnam(gname)
            groups[gname] = (user in g.gr_mem) or (os.getgid() == g.gr_gid)
        except KeyError:
            groups[gname] = False

    rules_files: list[str] = []
    for rdir in ("/etc/udev/rules.d", "/lib/udev/rules.d"):
        if os.path.isdir(rdir):
            for fname in sorted(os.listdir(rdir)):
                low = fname.lower()
                if any(k in low for k in ("usb", "android", "adb", "fastboot", "serial", "androfus", "plugdev")):
                    rules_files.append(os.path.join(rdir, fname))
    return {"user": user, "groups": groups, "rules_files": rules_files[:60]}


def generate_udev_rule(vid: str, pid: str, mode: str = "0660", group: str = "plugdev") -> str:
    """Generate a clean Linux udev rule snippet for a custom USB VID:PID."""
    v = vid.strip().lower().removeprefix("0x")
    p = pid.strip().lower().removeprefix("0x")
    if len(v) != 4 or len(p) != 4:
        raise ValueError("VID and PID must be 4 hexadecimal digits (e.g., 18d1 and 4ee7).")
    return (
        f'# Androfus udev rule for {v}:{p}\n'
        f'SUBSYSTEM=="usb", ATTR{{idVendor}}=="{v}", ATTR{{idProduct}}=="{p}", MODE="{mode}", GROUP="{group}", TAG+="uaccess"\n'
    )
