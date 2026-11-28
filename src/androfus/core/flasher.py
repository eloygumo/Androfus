"""ISO-to-USB flashing engine (Raw DD & Windows 10/11 UEFI/BIOS with WIM split & bypass)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from typing import Callable

from androfus.core.disks import (
    format_bytes,
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)
from androfus.core.iso import FAT32_MAX_FILE_BYTES, inspect_image

ProgressCallback = Callable[[float, str, float], None]  # percent, message, speed_mb_s


def build_win11_autounattend_xml(
    bypass_tpm: bool = True,
    bypass_ram: bool = True,
    bypass_secureboot: bool = True,
    bypass_nro: bool = True,
) -> str:
    """Generate a minimal Windows 11 autounattend.xml for LabConfig & local account bypass."""
    commands: list[str] = []
    order = 1
    if bypass_tpm:
        commands.append(
            f"""        <RunSynchronousCommand wcm:action="add">
          <Order>{order}</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassTPMCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>"""
        )
        order += 1
    if bypass_secureboot:
        commands.append(
            f"""        <RunSynchronousCommand wcm:action="add">
          <Order>{order}</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassSecureBootCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>"""
        )
        order += 1
    if bypass_ram:
        commands.append(
            f"""        <RunSynchronousCommand wcm:action="add">
          <Order>{order}</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassRAMCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>"""
        )
        order += 1
    if bypass_nro:
        commands.append(
            f"""        <RunSynchronousCommand wcm:action="add">
          <Order>{order}</Order>
          <Path>reg add HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\OOBE /v BypassNRO /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>"""
        )

    sync_block = "\n".join(commands)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend"
          xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
  <settings pass="windowsPE">
    <component name="Microsoft-Windows-Setup" processorArchitecture="amd64"
               publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS">
      <RunSynchronous>
{sync_block}
      </RunSynchronous>
    </component>
  </settings>
</unattend>
"""


def _run(cmd: list[str], dry_run: bool = False) -> None:
    if dry_run:
        return
    subprocess.run(cmd, check=True, env=system_env())


def flash_raw_iso(
    iso_path: str,
    device_path: str,
    verify: bool = False,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    chunk_size: int = 4 * 1024 * 1024,
) -> dict[str, object]:
    """Write an ISO/IMG directly to a removable USB device block-by-block."""
    if not os.path.isfile(iso_path):
        raise FileNotFoundError(f"Imagen no encontrada: {iso_path}")
    iso_size = os.path.getsize(iso_path)
    if iso_size <= 0:
        raise ValueError("El archivo de imagen está vacío.")

    if not dry_run:
        dev = validate_target_device(device_path)
        if dev.size_bytes < iso_size:
            raise ValueError(
                f"La imagen ({format_bytes(iso_size)}) es mayor que el USB ({format_bytes(dev.size_bytes)})."
            )
        unmount_device_partitions(device_path, dry_run=False)
    else:
        if progress_cb:
            progress_cb(15.0, f"[DRY-RUN] Desmontando particiones de {device_path}", 0.0)
            progress_cb(60.0, f"[DRY-RUN] Escribiendo {os.path.basename(iso_path)} en {device_path}", 120.0)
            progress_cb(100.0, "[DRY-RUN] Grabación RAW simulada correctamente.", 120.0)
        return {"mode": "dd", "dry_run": True, "bytes_written": iso_size, "verified": verify}

    if progress_cb:
        progress_cb(2.0, f"Preparando escritura directa en {device_path}...", 0.0)

    src_hasher = hashlib.sha256() if verify else None
    written = 0
    started = time.monotonic()
    last_emit = started

    with open(iso_path, "rb") as src, open(device_path, "wb", buffering=0) as dst:
        while True:
            chunk = src.read(chunk_size)
            if not chunk:
                break
            dst.write(chunk)
            if src_hasher is not None:
                src_hasher.update(chunk)
            written += len(chunk)
            now = time.monotonic()
            if progress_cb and (now - last_emit >= 0.25 or written == iso_size):
                elapsed = max(now - started, 0.001)
                speed = (written / (1024 * 1024)) / elapsed
                pct = (written / iso_size) * (80.0 if verify else 95.0)
                progress_cb(
                    pct,
                    f"Grabando {format_bytes(written)} / {format_bytes(iso_size)} ({speed:.1f} MiB/s)",
                    speed,
                )
                last_emit = now
        dst.flush()
        os.fsync(dst.fileno())

    _run(["sync"], dry_run=False)
    if shutil.which("partprobe", path=system_env()["PATH"]):
        subprocess.run(["partprobe", device_path], check=False, env=system_env())

    verified_ok = False
    if verify and src_hasher is not None:
        if progress_cb:
            progress_cb(82.0, "Verificando integridad SHA-256 en el USB...", 0.0)
        dst_hasher = hashlib.sha256()
        read_back = 0
        v_start = time.monotonic()
        with open(device_path, "rb", buffering=0) as chk:
            while read_back < written:
                to_read = min(chunk_size, written - read_back)
                buf = chk.read(to_read)
                if not buf:
                    break
                dst_hasher.update(buf)
                read_back += len(buf)
                elapsed = max(time.monotonic() - v_start, 0.001)
                speed = (read_back / (1024 * 1024)) / elapsed
                if progress_cb:
                    pct = 82.0 + (read_back / written) * 17.0
                    progress_cb(pct, f"Verificando {format_bytes(read_back)} / {format_bytes(written)}", speed)
        if dst_hasher.hexdigest() != src_hasher.hexdigest():
            raise RuntimeError("Error de verificación SHA-256: el contenido del USB no coincide con la ISO.")
        verified_ok = True

    if progress_cb:
        progress_cb(100.0, "USB booteable creado correctamente.", 0.0)
    return {"mode": "dd", "dry_run": False, "bytes_written": written, "verified": verified_ok}


def flash_windows_iso(
    iso_path: str,
    device_path: str,
    scheme: str = "gpt",
    label: str = "ANDROFUS_WIN",
    win11_bypass: bool = True,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Create a bootable Windows 10/11 USB (GPT UEFI or MBR) with automatic WIM splitting."""
    info = inspect_image(iso_path)
    clean_label = "".join(ch for ch in label.upper() if ch.isalnum() or ch in {"_", "-"})[:11] or "WIN_USB"
    scheme_low = scheme.lower()
    if scheme_low not in {"gpt", "mbr"}:
        raise ValueError("El esquema de partición debe ser 'gpt' o 'mbr'.")

    if dry_run:
        steps = [
            (10.0, f"[DRY-RUN] Limpiando firmas y creando tabla {scheme_low.upper()} en {device_path}"),
            (30.0, f"[DRY-RUN] Formateando partición principal ({clean_label})"),
            (65.0, f"[DRY-RUN] Extrayendo {info.filename} (split WIM: {info.has_large_wim})"),
            (85.0, f"[DRY-RUN] Inyectando autounattend.xml bypass Win11: {win11_bypass}"),
            (100.0, "[DRY-RUN] USB de Windows simulado correctamente."),
        ]
        for pct, msg in steps:
            if progress_cb:
                progress_cb(pct, msg, 0.0)
        return {
            "mode": "windows",
            "dry_run": True,
            "scheme": scheme_low,
            "split_wim": info.has_large_wim,
            "win11_bypass": win11_bypass,
        }

    dev = validate_target_device(device_path)
    if dev.size_bytes < info.size_bytes + 128 * 1024 * 1024:
        raise ValueError("El USB no tiene suficiente espacio para extraer la ISO de Windows.")

    unmount_device_partitions(device_path, dry_run=False)

    wimlib = shutil.which("wimlib-imagex")
    use_fat32_split = info.has_large_wim and wimlib is not None
    use_ntfs_split = info.has_large_wim and wimlib is None

    if progress_cb:
        progress_cb(8.0, f"Creando tabla {scheme_low.upper()} en {device_path}...", 0.0)

    _run(["wipefs", "-a", device_path])
    parted_table = "gpt" if scheme_low == "gpt" else "msdos"
    _run(["parted", "-s", device_path, "mklabel", parted_table])

    if use_ntfs_split:
        # Partition 1: NTFS data, Partition 2: 128 MiB FAT32 EFI boot
        _run(["parted", "-s", device_path, "mkpart", "primary", "ntfs", "1MiB", "-129MiB"])
        _run(["parted", "-s", device_path, "mkpart", "primary", "fat32", "-128MiB", "100%"])
        if scheme_low == "gpt":
            _run(["parted", "-s", device_path, "set", "2", "esp", "on"])
        else:
            _run(["parted", "-s", device_path, "set", "1", "boot", "on"])
    else:
        _run(["parted", "-s", device_path, "mkpart", "primary", "fat32", "1MiB", "100%"])
        if scheme_low == "gpt":
            _run(["parted", "-s", device_path, "set", "1", "esp", "on"])
        else:
            _run(["parted", "-s", device_path, "set", "1", "boot", "on"])

    _run(["udevadm", "settle"])
    part1 = partition_path(device_path, 1)

    if progress_cb:
        progress_cb(20.0, f"Formateando {part1}...", 0.0)

    if use_ntfs_split:
        part2 = partition_path(device_path, 2)
        _run(["mkfs.ntfs", "-Q", "-L", clean_label, part1])
        _run(["mkfs.fat", "-F", "32", "-n", "UEFI_BOOT", part2])
    else:
        _run(["mkfs.fat", "-F", "32", "-n", clean_label, part1])

    with tempfile.TemporaryDirectory(prefix="androfus-win-") as tmp_dir:
        iso_mnt = os.path.join(tmp_dir, "iso")
        usb_mnt = os.path.join(tmp_dir, "usb")
        efi_mnt = os.path.join(tmp_dir, "efi")
        os.makedirs(iso_mnt)
        os.makedirs(usb_mnt)
        os.makedirs(efi_mnt)

        try:
            _run(["mount", "-o", "loop,ro", iso_path, iso_mnt])
            _run(["mount", part1, usb_mnt])

            if progress_cb:
                progress_cb(30.0, "Copiando archivos de Windows al USB...", 0.0)

            wim_rel = os.path.normpath("sources/install.wim")
            copied_bytes = 0
            started = time.monotonic()

            for root, dirs, files in os.walk(iso_mnt):
                rel_root = os.path.relpath(root, iso_mnt)
                dst_root = usb_mnt if rel_root == "." else os.path.join(usb_mnt, rel_root)
                os.makedirs(dst_root, exist_ok=True)
                for fname in files:
                    src_file = os.path.join(root, fname)
                    rel_file = os.path.normpath(os.path.join(rel_root, fname))
                    if use_fat32_split and rel_file.lower() == wim_rel:
                        continue  # Handled via wimlib-imagex split below
                    dst_file = os.path.join(dst_root, fname)
                    shutil.copy2(src_file, dst_file)
                    copied_bytes += os.path.getsize(src_file)
                    if progress_cb and info.size_bytes > 0:
                        elapsed = max(time.monotonic() - started, 0.001)
                        speed = (copied_bytes / (1024 * 1024)) / elapsed
                        pct = min(78.0, 30.0 + (copied_bytes / info.size_bytes) * 48.0)
                        progress_cb(pct, f"Copiando {rel_file} ({speed:.1f} MiB/s)", speed)

            if use_fat32_split and wimlib is not None:
                src_wim = os.path.join(iso_mnt, "sources", "install.wim")
                dst_swm = os.path.join(usb_mnt, "sources", "install.swm")
                if progress_cb:
                    progress_cb(80.0, "Dividiendo sources/install.wim (> 4 GiB) en fragmentos .swm...", 0.0)
                _run([wimlib, "split", src_wim, dst_swm, "3800"])
            elif use_ntfs_split:
                part2 = partition_path(device_path, 2)
                _run(["mount", part2, efi_mnt])
                try:
                    efi_src = os.path.join(iso_mnt, "efi")
                    if os.path.isdir(efi_src):
                        shutil.copytree(efi_src, os.path.join(efi_mnt, "efi"), dirs_exist_ok=True)
                    boot_src = os.path.join(iso_mnt, "boot")
                    if os.path.isdir(boot_src):
                        shutil.copytree(boot_src, os.path.join(efi_mnt, "boot"), dirs_exist_ok=True)
                finally:
                    subprocess.run(["umount", efi_mnt], check=False, env=system_env())

            if win11_bypass:
                if progress_cb:
                    progress_cb(92.0, "Aplicando autounattend.xml (bypass TPM/RAM/SecureBoot/NRO)...", 0.0)
                xml_content = build_win11_autounattend_xml()
                with open(os.path.join(usb_mnt, "autounattend.xml"), "w", encoding="utf-8") as fh:
                    fh.write(xml_content)

            if progress_cb:
                progress_cb(96.0, "Sincronizando caché de escritura...", 0.0)
            _run(["sync"])
        finally:
            subprocess.run(["umount", usb_mnt], check=False, env=system_env())
            subprocess.run(["umount", iso_mnt], check=False, env=system_env())

    if progress_cb:
        progress_cb(100.0, "USB de Windows creado correctamente.", 0.0)
    return {
        "mode": "windows",
        "dry_run": False,
        "scheme": scheme_low,
        "split_wim": use_fat32_split,
        "ntfs_dual_partition": use_ntfs_split,
        "win11_bypass": win11_bypass,
    }
