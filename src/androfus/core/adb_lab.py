"""ADB & Fastboot discovery and safe wrapper utilities."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from androfus.core.disks import system_env


@dataclass(frozen=True)
class AndroidDevice:
    serial: str
    mode: str  # "adb" or "fastboot"
    state: str
    model: str = ""
    product: str = ""

    @property
    def display_name(self) -> str:
        extra = self.model or self.product
        label = f"{extra} — {self.serial}" if extra else self.serial
        return f"[{self.mode.upper()}] {label} ({self.state})"


def find_tool(binary_name: str) -> str | None:
    """Locate `adb` or `fastboot` in PATH or standard Android SDK locations."""
    found = shutil.which(binary_name)
    if found:
        return found
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "Android", "Sdk", "platform-tools", binary_name),
        os.path.join(home, "android-sdk", "platform-tools", binary_name),
        f"/usr/lib/android-sdk/platform-tools/{binary_name}",
    ]
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def parse_adb_devices(output: str) -> list[AndroidDevice]:
    devices: list[AndroidDevice] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        kv: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                kv[k] = v
        devices.append(
            AndroidDevice(
                serial=serial,
                mode="adb",
                state=state,
                model=kv.get("model", "").replace("_", " "),
                product=kv.get("product", ""),
            )
        )
    return devices


def parse_fastboot_devices(output: str) -> list[AndroidDevice]:
    devices: list[AndroidDevice] = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            devices.append(AndroidDevice(serial=parts[0], mode="fastboot", state=parts[1]))
    return devices


def list_android_devices() -> tuple[list[AndroidDevice], dict[str, str | None]]:
    tools = {"adb": find_tool("adb"), "fastboot": find_tool("fastboot")}
    found: list[AndroidDevice] = []
    if tools["adb"]:
        proc = subprocess.run(
            [tools["adb"], "devices", "-l"],
            capture_output=True,
            text=True,
            env=system_env(),
            timeout=10,
        )
        if proc.returncode == 0:
            found.extend(parse_adb_devices(proc.stdout))
    if tools["fastboot"]:
        proc = subprocess.run(
            [tools["fastboot"], "devices"],
            capture_output=True,
            text=True,
            env=system_env(),
            timeout=10,
        )
        if proc.returncode == 0:
            found.extend(parse_fastboot_devices(proc.stdout))
    return found, tools


def run_adb_command(serial: str | None, args: list[str], timeout: int = 30) -> tuple[int, str]:
    adb = find_tool("adb")
    if not adb:
        return 127, "No se encontró 'adb'. Instálalo con: sudo apt install adb"
    cmd = [adb]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=system_env(), timeout=timeout)
    out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    return proc.returncode, out.strip()


def run_fastboot_command(serial: str | None, args: list[str], timeout: int = 60) -> tuple[int, str]:
    fastboot = find_tool("fastboot")
    if not fastboot:
        return 127, "No se encontró 'fastboot'. Instálalo con: sudo apt install fastboot"
    cmd = [fastboot]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=system_env(), timeout=timeout)
    out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    return proc.returncode, out.strip()
