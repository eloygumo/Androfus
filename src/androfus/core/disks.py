"""Block device discovery and strict system-disk safety guards."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any

PROTECTED_MOUNTPOINTS = frozenset({
    "/",
    "/boot",
    "/boot/efi",
    "/efi",
    "/home",
    "/usr",
    "/var",
    "/etc",
    "/opt",
    "[SWAP]",
})

SBIN_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


class UnsafeDeviceError(ValueError):
    """Raised when a target block device is missing, non-removable, or a system disk."""


@dataclass(frozen=True)
class PartitionInfo:
    name: str
    path: str
    size_bytes: int
    fstype: str
    label: str
    mountpoints: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class BlockDevice:
    name: str
    path: str
    size_bytes: int
    model: str
    vendor: str
    transport: str
    removable: bool
    read_only: bool
    hotplug: bool
    serial: str
    is_system: bool
    partitions: tuple[PartitionInfo, ...] = field(default_factory=tuple)

    @property
    def display_name(self) -> str:
        parts = [p for p in (self.vendor.strip(), self.model.strip()) if p]
        label = " ".join(parts) if parts else self.name
        return f"{label} ({self.path} — {format_bytes(self.size_bytes)})"

    @property
    def active_mountpoints(self) -> list[str]:
        mounts: list[str] = []
        for part in self.partitions:
            for mp in part.mountpoints:
                if mp and mp != "[SWAP]":
                    mounts.append(mp)
        return mounts


def system_env() -> dict[str, str]:
    env = os.environ.copy()
    current = env.get("PATH", "")
    env["PATH"] = f"{current}:{SBIN_PATH}" if current else SBIN_PATH
    env.setdefault("LC_ALL", "C")
    return env


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 0:
        return "0 B"
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    value = float(size_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{size_bytes} B"


def partition_path(device_path: str, index: int) -> str:
    """Return the kernel path for partition `index` (1-based) on `device_path`."""
    if re.search(r"\d$", device_path):
        return f"{device_path}p{index}"
    return f"{device_path}{index}"


def _extract_mountpoints(node: dict[str, Any]) -> tuple[str, ...]:
    raw = node.get("mountpoints")
    if isinstance(raw, list):
        return tuple(str(m) for m in raw if m)
    single = node.get("mountpoint")
    if single:
        return (str(single),)
    return ()


def _collect_all_mountpoints(node: dict[str, Any]) -> list[str]:
    found = list(_extract_mountpoints(node))
    for child in node.get("children") or []:
        found.extend(_collect_all_mountpoints(child))
    return found


def _is_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes"}
    return False


def is_system_disk_node(node: dict[str, Any]) -> bool:
    """Return True if this block device or any descendant hosts an OS mountpoint."""
    for mp in _collect_all_mountpoints(node):
        if mp in PROTECTED_MOUNTPOINTS:
            return True
    return False


def _collect_partitions(node: dict[str, Any]) -> list[PartitionInfo]:
    result: list[PartitionInfo] = []
    for child in node.get("children") or []:
        if child.get("type") == "part":
            name = str(child.get("name") or "")
            path = str(child.get("path") or f"/dev/{name}")
            size = int(child.get("size") or 0)
            result.append(
                PartitionInfo(
                    name=name,
                    path=path,
                    size_bytes=size,
                    fstype=str(child.get("fstype") or ""),
                    label=str(child.get("label") or ""),
                    mountpoints=_extract_mountpoints(child),
                )
            )
    return result


def parse_lsblk_json(payload: dict[str, Any], include_non_usb: bool = False) -> list[BlockDevice]:
    """Parse `lsblk -J -b` JSON into BlockDevice instances with safety filtering."""
    devices: list[BlockDevice] = []
    for node in payload.get("blockdevices") or []:
        if node.get("type") != "disk":
            continue
        name = str(node.get("name") or "")
        if name.startswith(("loop", "ram", "zram", "sr", "fd")):
            continue
        path = str(node.get("path") or f"/dev/{name}")
        size = int(node.get("size") or 0)
        tran = str(node.get("tran") or "").lower()
        rm = _is_bool(node.get("rm"))
        ro = _is_bool(node.get("ro"))
        hotplug = _is_bool(node.get("hotplug"))
        is_sys = is_system_disk_node(node)
        is_usb_like = tran in {"usb", "mmc"} or rm or hotplug

        if not include_non_usb:
            if is_sys or not is_usb_like or size <= 0:
                continue

        devices.append(
            BlockDevice(
                name=name,
                path=path,
                size_bytes=size,
                model=str(node.get("model") or "").strip(),
                vendor=str(node.get("vendor") or "").strip(),
                transport=tran,
                removable=rm,
                read_only=ro,
                hotplug=hotplug,
                serial=str(node.get("serial") or "").strip(),
                is_system=is_sys,
                partitions=tuple(_collect_partitions(node)),
            )
        )
    return devices


def query_lsblk() -> dict[str, Any]:
    cols = "NAME,PATH,SIZE,MODEL,VENDOR,TRAN,RM,RO,HOTPLUG,MOUNTPOINTS,FSTYPE,LABEL,SERIAL,TYPE"
    cmd = ["lsblk", "-J", "-b", "-o", cols]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=system_env())
    if proc.returncode != 0:
        # Fallback for older util-linux without MOUNTPOINTS
        cols_old = "NAME,PATH,SIZE,MODEL,VENDOR,TRAN,RM,RO,HOTPLUG,MOUNTPOINT,FSTYPE,LABEL,SERIAL,TYPE"
        proc = subprocess.run(
            ["lsblk", "-J", "-b", "-o", cols_old],
            capture_output=True,
            text=True,
            env=system_env(),
            check=True,
        )
    return json.loads(proc.stdout)


def list_usb_disks() -> list[BlockDevice]:
    """Return safe, non-system removable/USB block devices."""
    return parse_lsblk_json(query_lsblk(), include_non_usb=False)


def list_all_disks() -> list[BlockDevice]:
    """Return all physical disks (used for diagnostics and safety checks)."""
    return parse_lsblk_json(query_lsblk(), include_non_usb=True)


def validate_target_device(device_path: str, lsblk_payload: dict[str, Any] | None = None) -> BlockDevice:
    """Strictly verify `device_path` is a safe removable/USB whole disk."""
    if not device_path or not device_path.startswith("/dev/"):
        raise UnsafeDeviceError(f"Ruta de dispositivo inválida: {device_path!r}")

    resolved = os.path.realpath(device_path) if os.path.exists(device_path) else device_path
    payload = lsblk_payload if lsblk_payload is not None else query_lsblk()
    all_disks = parse_lsblk_json(payload, include_non_usb=True)

    matched = next((d for d in all_disks if d.path in {device_path, resolved}), None)
    if matched is None:
        raise UnsafeDeviceError(
            f"El dispositivo {device_path} no existe como disco completo (¿pasaste una partición?)."
        )
    if matched.is_system:
        raise UnsafeDeviceError(
            f"BLOQUEO DE SEGURIDAD: {matched.path} contiene particiones del sistema operativo."
        )
    if matched.read_only:
        raise UnsafeDeviceError(f"El dispositivo {matched.path} está en modo solo lectura.")
    if not (matched.transport in {"usb", "mmc"} or matched.removable or matched.hotplug):
        raise UnsafeDeviceError(
            f"BLOQUEO DE SEGURIDAD: {matched.path} ({matched.transport or 'interno'}) no es una unidad USB extraíble."
        )
    if matched.size_bytes <= 0:
        raise UnsafeDeviceError(f"El dispositivo {matched.path} no tiene medio insertado (0 bytes).")
    return matched


def unmount_device_partitions(device_path: str, dry_run: bool = False) -> list[str]:
    """Unmount all mounted partitions belonging to `device_path`."""
    device = validate_target_device(device_path)
    unmounted: list[str] = []
    for part in device.partitions:
        for mp in part.mountpoints:
            if not mp or mp == "[SWAP]":
                continue
            if not dry_run:
                subprocess.run(
                    ["umount", "-f", part.path],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=system_env(),
                )
            unmounted.append(f"{part.path} ({mp})")
    return unmounted
