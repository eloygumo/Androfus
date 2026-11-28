"""Deep USB Descriptor Inspector, USB Hub Tree, Kernel Logs & System Self-Test."""

from __future__ import annotations

import grp
import json
import os
import pwd
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone

from androfus.core.adb_lab import find_tool
from androfus.core.config import config_dir_path
from androfus.core.disks import system_env


@dataclass(frozen=True)
class UsbInterfaceDetail:
    name: str
    b_interface_class: str
    b_interface_subclass: str
    b_interface_protocol: str
    driver: str
    endpoints: tuple[str, ...] = field(default_factory=tuple)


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
    driver: str = "-"
    interfaces: tuple[UsbInterfaceDetail, ...] = field(default_factory=tuple)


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


def _read_driver_name(dev_or_iface_dir: str) -> str:
    link = os.path.join(dev_or_iface_dir, "driver")
    if os.path.islink(link):
        return os.path.basename(os.path.realpath(link))
    return "-"


def inspect_usb_interfaces(dev_dir: str) -> list[UsbInterfaceDetail]:
    details: list[UsbInterfaceDetail] = []
    for sub in sorted(os.listdir(dev_dir)):
        iface_dir = os.path.join(dev_dir, sub)
        bclass = _read_sys(os.path.join(iface_dir, "bInterfaceClass"))
        if not bclass:
            continue
        eps: list[str] = []
        for ep_name in sorted(os.listdir(iface_dir)):
            if ep_name.startswith("ep_"):
                ep_dir = os.path.join(iface_dir, ep_name)
                addr = _read_sys(os.path.join(ep_dir, "bEndpointAddress"))
                direction = _read_sys(os.path.join(ep_dir, "direction"))
                etype = _read_sys(os.path.join(ep_dir, "type"))
                maxpkt = _read_sys(os.path.join(ep_dir, "wMaxPacketSize"))
                eps.append(f"{addr} {direction} {etype} (max={maxpkt})")
        details.append(
            UsbInterfaceDetail(
                name=sub,
                b_interface_class=bclass,
                b_interface_subclass=_read_sys(os.path.join(iface_dir, "bInterfaceSubClass")) or "-",
                b_interface_protocol=_read_sys(os.path.join(iface_dir, "bInterfaceProtocol")) or "-",
                driver=_read_driver_name(iface_dir),
                endpoints=tuple(eps),
            )
        )
    return details


def list_usb_descriptors(sysfs_root: str = "/sys/bus/usb/devices") -> list[UsbDescriptorInfo]:
    """Read detailed USB hardware descriptors, interfaces, endpoints & drivers from Linux sysfs."""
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
                driver=_read_driver_name(dev_dir),
                interfaces=tuple(inspect_usb_interfaces(dev_dir)),
            )
        )
    return items


def build_usb_tree() -> str:
    """Return USB hub/device topology tree via `lsusb -t` or sysfs fallback."""
    env = system_env()
    lsusb = shutil.which("lsusb", path=env["PATH"])
    if lsusb:
        proc = subprocess.run([lsusb, "-t"], capture_output=True, text=True, env=env, timeout=10)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    lines = ["Árbol USB (sysfs):"]
    for d in list_usb_descriptors():
        lines.append(f"  └─ {d.sys_name} [{d.vid_pid}] {d.manufacturer} {d.product} ({d.speed_mbps} Mbps, driver={d.driver})")
    return "\n".join(lines)


def _usb_history_path() -> str:
    return os.path.join(config_dir_path(), "usb_history.json")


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
    try:
        with open(_usb_history_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def read_recent_kernel_usb_logs(lines: int = 80) -> str:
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
        "Usa el monitor udev en vivo o ejecuta: sudo dmesg -T | grep -i usb"
    )


def read_power_and_thermals() -> dict[str, list[str]]:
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
    """Audit all required and optional USB suite dependencies on Linux."""
    env_path = system_env()["PATH"]
    checks: list[SelfTestCheck] = []

    req_bins = [
        ("lsblk", "Core", "Listado seguro de discos"),
        ("parted", "Particiones", "Gestor GPT/MBR"),
        ("sfdisk", "Particiones", "Tablas y backups de particiones"),
        ("mkfs.fat", "Formateo", "FAT16/FAT32 (dosfstools)"),
        ("mkfs.exfat", "Formateo", "exFAT (exfatprogs)"),
        ("mkfs.ntfs", "Formateo", "NTFS (ntfs-3g)"),
        ("mkfs.ext4", "Formateo", "ext2/ext3/ext4 (e2fsprogs)"),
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
        ("sgdisk", "Particiones", "Conversión GPT<->MBR y reparación GPT", "sudo apt install gdisk"),
        ("mkfs.btrfs", "Formateo", "Btrfs (btrfs-progs)", "sudo apt install btrfs-progs"),
        ("mkfs.xfs", "Formateo", "XFS (xfsprogs)", "sudo apt install xfsprogs"),
        ("mkfs.f2fs", "Formateo", "F2FS flash (f2fs-tools)", "sudo apt install f2fs-tools"),
        ("mkudffs", "Formateo", "UDF (udftools)", "sudo apt install udftools"),
        ("smartctl", "Diagnóstico", "Salud SMART y temperatura USB", "sudo apt install smartmontools"),
        ("cryptsetup", "Seguridad", "Volúmenes cifrados LUKS2", "sudo apt install cryptsetup"),
        ("usbguard", "Seguridad", "Políticas USBGuard", "sudo apt install usbguard"),
        ("clamscan", "Seguridad", "Antivirus ClamAV", "sudo apt install clamav"),
        ("rsync", "Backups", "Copias incrementales rápidas", "sudo apt install rsync"),
        ("zstd", "Imágenes", "Compresión rápida zstd", "sudo apt install zstd"),
        ("lsusb", "Inspector", "Árbol y descriptores USB", "sudo apt install usbutils"),
        ("gio", "Dev/MTP", "Acceso MTP GIO", "sudo apt install libglib2.0-bin"),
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

    for label, tool in [("adb", find_tool("adb")), ("fastboot", find_tool("fastboot"))]:
        checks.append(
            SelfTestCheck(
                name=label,
                category="DevTools",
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
