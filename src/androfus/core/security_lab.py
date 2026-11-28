"""Security Lab: Autorun Vaccine, USB Malware Triage/Quarantine & BadUSB HID Guard."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable

from androfus.core.disks import system_env

SUSPICIOUS_DOUBLE_EXT = (
    ".pdf.exe", ".doc.exe", ".docx.exe", ".jpg.exe", ".png.exe",
    ".txt.exe", ".mp3.exe", ".pdf.scr", ".jpg.scr", ".zip.exe",
)
SUSPICIOUS_SCRIPTS = (".vbs", ".vbe", ".jse", ".wsf", ".hta", ".ps1", ".bat", ".cmd")


@dataclass(frozen=True)
class MalwareFinding:
    path: str
    reason: str
    severity: str  # "HIGH" or "MEDIUM"
    size_bytes: int


@dataclass(frozen=True)
class UsbHidDevice:
    sys_name: str
    vid_pid: str
    manufacturer: str
    product: str
    interface_info: str


def check_autorun_vaccine(mountpoint: str) -> str:
    """Return `VACCINATED`, `SUSPICIOUS_FILE`, or `UNPROTECTED` for `mountpoint`."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje no válido: {mountpoint}")
    for entry in os.listdir(mountpoint):
        if entry.lower() == "autorun.inf":
            full = os.path.join(mountpoint, entry)
            if os.path.isdir(full):
                return "VACCINATED"
            return "SUSPICIOUS_FILE"
    return "UNPROTECTED"


def apply_autorun_vaccine(mountpoint: str) -> dict[str, str]:
    """Create a read-only `autorun.inf/` folder + marker so autorun malware cannot create a file."""
    status = check_autorun_vaccine(mountpoint)
    target_dir = os.path.join(mountpoint, "autorun.inf")
    if status == "SUSPICIOUS_FILE":
        quarantine_files(mountpoint, [os.path.join(mountpoint, e) for e in os.listdir(mountpoint) if e.lower() == "autorun.inf"])

    os.makedirs(target_dir, exist_ok=True)
    marker = os.path.join(target_dir, ".androfus_vaccine.lock")
    if not os.path.exists(marker):
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("Androfus Autorun Vaccine Active — Protected against autorun.inf drops.\n")
    try:
        os.chmod(marker, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        os.chmod(target_dir, stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    except OSError:
        pass
    return {"mountpoint": mountpoint, "status": "VACCINATED", "path": target_dir}


def scan_usb_malware(mountpoint: str) -> list[MalwareFinding]:
    """Scan a mounted USB directory for autorun drops, double-extensions, and hidden script payloads."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje no válido: {mountpoint}")

    findings: list[MalwareFinding] = []
    for root, dirs, files in os.walk(mountpoint):
        if ".androfus_quarantine" in dirs:
            dirs.remove(".androfus_quarantine")
        for fname in files:
            full = os.path.join(root, fname)
            low = fname.lower()
            try:
                sz = os.path.getsize(full)
            except OSError:
                sz = 0

            if low == "autorun.inf" and not os.path.basename(root).lower() == "autorun.inf":
                findings.append(MalwareFinding(full, "Archivo autorun.inf sospechoso en el USB", "HIGH", sz))
            elif any(low.endswith(ext) for ext in SUSPICIOUS_DOUBLE_EXT):
                findings.append(MalwareFinding(full, "Doble extensión ejecutable engañosa (.ext.exe/.scr)", "HIGH", sz))
            elif low.endswith(SUSPICIOUS_SCRIPTS):
                findings.append(MalwareFinding(full, f"Script potencialmente peligroso ({os.path.splitext(low)[1]})", "MEDIUM", sz))
            elif low.endswith(".lnk") and root == mountpoint:
                findings.append(MalwareFinding(full, "Acceso directo (.lnk) sospechoso en la raíz del USB", "MEDIUM", sz))

    return findings


def quarantine_files(mountpoint: str, file_paths: list[str]) -> tuple[int, list[str]]:
    """Safely move flagged files into `<mountpoint>/.androfus_quarantine/` with `0400` permissions."""
    q_dir = os.path.join(mountpoint, ".androfus_quarantine")
    os.makedirs(q_dir, exist_ok=True)
    moved = 0
    errors: list[str] = []
    for src in file_paths:
        if not os.path.exists(src):
            continue
        base = os.path.basename(src)
        dst = os.path.join(q_dir, f"{base}.quarantined")
        idx = 1
        while os.path.exists(dst):
            dst = os.path.join(q_dir, f"{base}.{idx}.quarantined")
            idx += 1
        try:
            shutil.move(src, dst)
            try:
                os.chmod(dst, stat.S_IRUSR)
            except OSError:
                pass
            moved += 1
        except OSError as exc:
            errors.append(f"{base}: {exc}")
    return moved, errors


def _read_sys_str(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def list_usb_hid_devices(sysfs_root: str = "/sys/bus/usb/devices") -> list[UsbHidDevice]:
    """Inspect connected USB HID (Class 03 — keyboards/mice/BadUSB) devices via sysfs."""
    devices: list[UsbHidDevice] = []
    if not os.path.isdir(sysfs_root):
        return devices

    for entry in sorted(os.listdir(sysfs_root)):
        dev_dir = os.path.join(sysfs_root, entry)
        vid = _read_sys_str(os.path.join(dev_dir, "idVendor"))
        pid = _read_sys_str(os.path.join(dev_dir, "idProduct"))
        if not vid or not pid:
            continue

        hid_ifaces: list[str] = []
        for sub in sorted(os.listdir(dev_dir)):
            iface_dir = os.path.join(dev_dir, sub)
            bclass = _read_sys_str(os.path.join(iface_dir, "bInterfaceClass"))
            if bclass == "03":
                proto = _read_sys_str(os.path.join(iface_dir, "bInterfaceProtocol"))
                role = {"01": "Keyboard (HID)", "02": "Mouse (HID)"}.get(proto, f"HID proto={proto or '00'}")
                hid_ifaces.append(role)

        if hid_ifaces:
            devices.append(
                UsbHidDevice(
                    sys_name=entry,
                    vid_pid=f"{vid}:{pid}",
                    manufacturer=_read_sys_str(os.path.join(dev_dir, "manufacturer")) or "Unknown",
                    product=_read_sys_str(os.path.join(dev_dir, "product")) or "USB HID Device",
                    interface_info=", ".join(hid_ifaces),
                )
            )
    return devices


class BadUsbMonitor:
    """Real-time `udevadm monitor` watcher alerting on newly attached USB HID devices."""

    def __init__(self, on_event: Callable[[str], None]) -> None:
        self.on_event = on_event
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.is_running:
            return
        self._stop.clear()
        self._proc = subprocess.Popen(
            ["udevadm", "monitor", "--udev", "--subsystem-match=usb"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=system_env(),
        )
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        known = {d.sys_name for d in list_usb_hid_devices()}
        for line in self._proc.stdout:
            if self._stop.is_set():
                break
            stripped = line.strip()
            if "add" in stripped and "/usb" in stripped:
                current = list_usb_hid_devices()
                for dev in current:
                    if dev.sys_name not in known:
                        known.add(dev.sys_name)
                        self.on_event(
                            f"[ALERTA HID] Nuevo dispositivo conectado: {dev.product} ({dev.vid_pid}) [{dev.interface_info}]"
                        )
            if stripped.startswith("UDEV"):
                self.on_event(stripped)

    def stop(self) -> None:
        self._stop.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
