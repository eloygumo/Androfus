"""Kernel, USB Descriptors, Power/Thermals, History & System Self-Test (Auto-Triage)."""

from __future__ import annotations

import grp
import json
import os
import pwd
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone

from androfus.core.adb_lab import find_tool
from androfus.core.disks import system_env
from androfus.core.vm_lab import detect_vm_capabilities


@dataclass(frozen=True)
class UsbDescriptorInfo:
    sys_name: str
    vid_pid: str
    manufacturer: str
    product: str
    serial: str
    usb_version: str
    speed_mbps: str
    max_power: str
    device_class: str


@dataclass(frozen=True)
class SelfTestCheck:
    name: str
    category: str
    status: str  # "OK", "MISSING_OPTIONAL", "MISSING_REQUIRED"
    detail: str
    fix_hint: str = ""


def _read_sys(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def list_usb_descriptors(sysfs_root: str = "/sys/bus/usb/devices") -> list[UsbDescriptorInfo]:
    """Read detailed USB hardware descriptors directly from Linux sysfs."""
    items: list[UsbDescriptorInfo] = []
    if not os.path.isdir(sysfs_root):
        return items
    for entry in sorted(os.listdir(sysfs_root)):
        dev_dir = os.path.join(sysfs_root, entry)
        vid = _read_sys(os.path.join(dev_dir, "idVendor"))
        pid = _read_sys(os.path.join(dev_dir, "idProduct"))
        if not vid or not pid:
            continue
        items.append(
            UsbDescriptorInfo(
                sys_name=entry,
                vid_pid=f"{vid}:{pid}",
                manufacturer=_read_sys(os.path.join(dev_dir, "manufacturer")) or "Generic",
                product=_read_sys(os.path.join(dev_dir, "product")) or "USB Device",
                serial=_read_sys(os.path.join(dev_dir, "serial")) or "-",
                usb_version=_read_sys(os.path.join(dev_dir, "version")) or "-",
                speed_mbps=_read_sys(os.path.join(dev_dir, "speed")) or "-",
                max_power=_read_sys(os.path.join(dev_dir, "bMaxPower")) or "-",
                device_class=_read_sys(os.path.join(dev_dir, "bDeviceClass")) or "-",
            )
        )
    return items


def _usb_history_path() -> str:
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(cfg, "androfus", "usb_history.json")


def record_usb_history(descriptors: list[UsbDescriptorInfo]) -> list[dict[str, str]]:
    path = _usb_history_path()
    history = load_usb_history()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    by_key = {f"{item.get('vid_pid')}|{item.get('serial')}": item for item in history}
    for d in descriptors:
        key = f"{d.vid_pid}|{d.serial}"
        by_key[key] = {
            "vid_pid": d.vid_pid,
            "product": f"{d.manufacturer} {d.product}".strip(),
            "serial": d.serial,
            "speed_mbps": d.speed_mbps,
            "last_seen": now,
        }
    updated = sorted(by_key.values(), key=lambda x: x.get("last_seen", ""), reverse=True)[:100]
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(updated, fh, indent=2, ensure_ascii=False)
    except OSError:
        pass
    return updated


def load_usb_history() -> list[dict[str, str]]:
    path = _usb_history_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def read_recent_kernel_usb_logs(lines: int = 80) -> str:
    """Fetch recent USB/disk kernel log lines using dmesg or journalctl -k."""
    env = system_env()
    for cmd in (["dmesg", "-T"], ["journalctl", "-k", "-n", str(lines), "--no-pager"]):
        if not shutil.which(cmd[0], path=env["PATH"]):
            continue
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=10)
        if proc.returncode == 0 and proc.stdout.strip():
            filtered = [
                ln for ln in proc.stdout.splitlines()
                if any(k in ln.lower() for k in ("usb", "sd", "nvme", "xhci", "ehci", "uas", "scsi", "tty"))
            ]
            tail = filtered[-lines:] if filtered else proc.stdout.splitlines()[-lines:]
            return "\n".join(tail)
    return (
        "No se pudieron leer logs del kernel sin privilegios (dmesg_restrict activo).\n"
        "Ejecuta 'sudo dmesg -T | grep -i usb' o 'udevadm monitor' en la pestaña en vivo."
    )


def read_power_and_thermals() -> dict[str, list[str]]:
    """Read Linux thermal zones, hwmon temperatures, battery power_supply & USB bMaxPower."""
    thermals: list[str] = []
    tz_root = "/sys/class/thermal"
    if os.path.isdir(tz_root):
        for tz in sorted(os.listdir(tz_root)):
            if not tz.startswith("thermal_zone"):
                continue
            ztype = _read_sys(os.path.join(tz_root, tz, "type")) or tz
            raw_t = _read_sys(os.path.join(tz_root, tz, "temp"))
            if raw_t.lstrip("-").isdigit():
                thermals.append(f"{ztype}: {int(raw_t) / 1000.0:.1f} °C")

    supplies: list[str] = []
    ps_root = "/sys/class/power_supply"
    if os.path.isdir(ps_root):
        for ps in sorted(os.listdir(ps_root)):
            pdir = os.path.join(ps_root, ps)
            status = _read_sys(os.path.join(pdir, "status")) or _read_sys(os.path.join(pdir, "online"))
            cap = _read_sys(os.path.join(pdir, "capacity"))
            extra = f" ({cap}%)" if cap else ""
            supplies.append(f"{ps}: {status or 'active'}{extra}")

    usb_power = [
        f"{d.manufacturer} {d.product} [{d.vid_pid}] — MaxPower: {d.max_power}, Speed: {d.speed_mbps} Mbps"
        for d in list_usb_descriptors()
    ]
    return {"thermals": thermals, "power_supplies": supplies, "usb_power": usb_power}


def run_system_self_test() -> list[SelfTestCheck]:
    """Audit all required and optional Linux dependencies for Androfus."""
    env_path = system_env()["PATH"]
    checks: list[SelfTestCheck] = []

    req_bins = [
        ("lsblk", "Core", "Listado seguro de discos"),
        ("parted", "Discos", "Particionado GPT/MBR"),
        ("mkfs.fat", "Formateo", "Sistema FAT32 (dosfstools)"),
        ("mkfs.exfat", "Formateo", "Sistema exFAT (exfatprogs)"),
        ("mkfs.ntfs", "Formateo", "Sistema NTFS (ntfs-3g)"),
        ("mkfs.ext4", "Formateo", "Sistema ext4 (e2fsprogs)"),
        ("pkexec", "Seguridad", "Elevación Polkit sin root en GUI"),
        ("7z", "ISOs", "Inspector interno de archivos ISO"),
    ]
    for tool, cat, desc in req_bins:
        found = shutil.which(tool, path=env_path)
        checks.append(
            SelfTestCheck(
                name=tool,
                category=cat,
                status="OK" if found else "MISSING_REQUIRED",
                detail=found or f"Falta {desc}",
                fix_hint="" if found else f"sudo apt install {tool}",
            )
        )

    opt_bins = [
        ("wimlib-imagex", "Windows 11", "Dividir install.wim > 4 GiB", "sudo apt install wimtools"),
        ("grub-install", "MultiBoot", "Instalador GRUB2", "sudo apt install grub2-common"),
        ("zstd", "Imágenes", "Compresión rápida zstd", "sudo apt install zstd"),
        ("lsusb", "Hardware", "Inspector USB detallado", "sudo apt install usbutils"),
        ("pcsc_scan", "NFC", "Escáner PC/SC para lectores USB NFC", "sudo apt install pcsc-tools"),
        ("nfc-list", "NFC", "Herramientas libnfc", "sudo apt install libnfc-bin"),
    ]
    for tool, cat, desc, fix in opt_bins:
        found = shutil.which(tool, path=env_path)
        checks.append(
            SelfTestCheck(
                name=tool,
                category=cat,
                status="OK" if found else "MISSING_OPTIONAL",
                detail=found or desc,
                fix_hint="" if found else fix,
            )
        )

    vm_caps = detect_vm_capabilities()
    checks.append(
        SelfTestCheck(
            name="qemu-system-x86_64",
            category="AndroBox VM",
            status="OK" if vm_caps.qemu_path else "MISSING_OPTIONAL",
            detail=f"{vm_caps.qemu_path} (KVM={'Sí' if vm_caps.kvm_available else 'No'})"
            if vm_caps.qemu_path
            else "Emulador QEMU x86_64 no instalado",
            fix_hint="" if vm_caps.qemu_path else "sudo apt install qemu-system-x86 ovmf",
        )
    )

    for label, tool in [("adb", find_tool("adb")), ("fastboot", find_tool("fastboot"))]:
        checks.append(
            SelfTestCheck(
                name=label,
                category="Android",
                status="OK" if tool else "MISSING_OPTIONAL",
                detail=tool or f"{label} no encontrado",
                fix_hint="" if tool else f"sudo apt install {label}",
            )
        )

    for mod_name, pkg in [("cryptography", "python3-cryptography"), ("serial", "python3-serial")]:
        try:
            __import__(mod_name)
            ok = True
        except ImportError:
            ok = False
        checks.append(
            SelfTestCheck(
                name=f"python3-{mod_name}",
                category="Python",
                status="OK" if ok else "MISSING_OPTIONAL",
                detail="Instalado" if ok else "Fallback nativo activo",
                fix_hint="" if ok else f"sudo apt install {pkg}",
            )
        )

    # Check dialout group membership
    user = pwd.getpwuid(os.getuid()).pw_name
    try:
        dialout_members = grp.getgrnam("dialout").gr_mem
        in_dialout = user in dialout_members or os.getgid() == grp.getgrnam("dialout").gr_gid
    except KeyError:
        in_dialout = True
    checks.append(
        SelfTestCheck(
            name="grupo dialout (UART)",
            category="Permisos",
            status="OK" if in_dialout else "MISSING_OPTIONAL",
            detail=f"Usuario '{user}' en dialout" if in_dialout else f"'{user}' no está en dialout",
            fix_hint="" if in_dialout else f"sudo usermod -aG dialout {user}",
        )
    )
    return checks
