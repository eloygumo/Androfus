"""AndroBox VM — QEMU / KVM x86_64 launcher for testing ISOs and bootable USBs."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from androfus.core.disks import system_env

OVMF_CODE_CANDIDATES = (
    "/usr/share/OVMF/OVMF_CODE_4M.fd",
    "/usr/share/OVMF/OVMF_CODE.fd",
    "/usr/share/edk2/ovmf/OVMF_CODE.fd",
    "/usr/share/qemu/OVMF.fd",
)


@dataclass(frozen=True)
class VmCapabilities:
    qemu_path: str | None
    kvm_available: bool
    ovmf_code_path: str | None

    @property
    def ready(self) -> bool:
        return self.qemu_path is not None


def detect_vm_capabilities() -> VmCapabilities:
    qemu = shutil.which("qemu-system-x86_64", path=system_env()["PATH"])
    kvm = os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK)
    ovmf = next((p for p in OVMF_CODE_CANDIDATES if os.path.isfile(p)), None)
    return VmCapabilities(qemu_path=qemu, kvm_available=kvm, ovmf_code_path=ovmf)


def build_qemu_command(
    source_path: str,
    source_type: str = "iso",
    ram_mb: int = 2048,
    cpus: int = 2,
    uefi: bool = True,
    enable_kvm: bool = True,
    caps: VmCapabilities | None = None,
) -> list[str]:
    """Construct a safe QEMU x86_64 invocation for booting an ISO or raw USB drive."""
    if source_type not in {"iso", "usb"}:
        raise ValueError("source_type debe ser 'iso' o 'usb'.")
    resolved_caps = caps or detect_vm_capabilities()
    qemu = resolved_caps.qemu_path or "qemu-system-x86_64"

    ram_clamped = max(512, min(32768, int(ram_mb)))
    cpu_clamped = max(1, min(16, int(cpus)))

    cmd = [
        qemu,
        "-name", "AndroBox VM (Androfus)",
        "-m", str(ram_clamped),
        "-smp", str(cpu_clamped),
        "-vga", "virtio",
        "-usb",
        "-device", "usb-tablet",
        "-netdev", "user,id=net0",
        "-device", "e1000,netdev=net0",
    ]

    if enable_kvm and resolved_caps.kvm_available:
        cmd.extend(["-enable-kvm", "-cpu", "host"])
    else:
        cmd.extend(["-cpu", "qemu64"])

    if uefi and resolved_caps.ovmf_code_path:
        cmd.extend(["-drive", f"if=pflash,format=raw,readonly=on,file={resolved_caps.ovmf_code_path}"])

    if source_type == "iso":
        cmd.extend(["-cdrom", source_path, "-boot", "d"])
    else:
        cmd.extend(["-drive", f"file={source_path},format=raw,if=virtio,readonly=on", "-boot", "c"])

    return cmd


def launch_vm(
    source_path: str,
    source_type: str = "iso",
    ram_mb: int = 2048,
    cpus: int = 2,
    uefi: bool = True,
    enable_kvm: bool = True,
) -> subprocess.Popen[str]:
    """Start QEMU VM process. Raises FileNotFoundError with install hint if QEMU is absent."""
    caps = detect_vm_capabilities()
    if not caps.qemu_path:
        raise FileNotFoundError(
            "No se encontró 'qemu-system-x86_64'. Instálalo con: sudo apt install qemu-system-x86 ovmf"
        )
    if source_type == "iso" and not os.path.isfile(source_path):
        raise FileNotFoundError(f"ISO no encontrada: {source_path}")
    if source_type == "usb" and not os.path.exists(source_path):
        raise FileNotFoundError(f"Dispositivo USB no encontrado: {source_path}")

    cmd = build_qemu_command(
        source_path=source_path,
        source_type=source_type,
        ram_mb=ram_mb,
        cpus=cpus,
        uefi=uefi,
        enable_kvm=enable_kvm,
        caps=caps,
    )
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=system_env())
