"""ISO/IMG/Compressed flashing engine: RAW DD, ETA, Multi-USB, Windows 10/11 & Linux Persistence."""

from __future__ import annotations

import concurrent.futures
import gzip
import hashlib
import lzma
import os
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from typing import Callable, Iterator

from androfus.core.disks import (
    format_bytes,
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)
from androfus.core.iso import detect_compression, inspect_image

ProgressCallback = Callable[[float, str, float], None]  # percent, message, speed_mb_s


def format_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400:
        return "--:--"
    mins, secs = divmod(int(seconds), 60)
    return f"{mins:02d}:{secs:02d}"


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


@contextmanager
def open_decompressed_image_stream(path: str) -> Iterator[tuple[object, int]]:
    """Open raw or compressed (`.gz`, `.xz`, `.zst`, `.zip`) image for sequential reading."""
    comp = detect_compression(path)
    if comp == "none":
        with open(path, "rb") as fh:
            yield fh, os.path.getsize(path)
        return

    if comp == "gzip":
        with gzip.open(path, "rb") as fh:
            yield fh, 0
        return

    if comp == "xz":
        with lzma.open(path, "rb") as fh:
            yield fh, 0
        return

    if comp == "zip":
        with zipfile.ZipFile(path, "r") as zf:
            target = next(
                (zi for zi in zf.infolist() if not zi.is_dir() and zi.filename.lower().endswith((".iso", ".img", ".raw"))),
                next((zi for zi in zf.infolist() if not zi.is_dir()), None),
            )
            if target is None:
                raise ValueError("El archivo ZIP no contiene ninguna imagen válida.")
            with zf.open(target, "r") as member:
                yield member, target.file_size
        return

    if comp == "zstd":
        zstd_bin = shutil.which("zstd", path=system_env()["PATH"])
        if not zstd_bin:
            raise RuntimeError("Falta 'zstd' para descomprimir imágenes .zst (sudo apt install zstd).")
        proc = subprocess.Popen([zstd_bin, "-d", "-c", path], stdout=subprocess.PIPE, env=system_env())
        try:
            assert proc.stdout is not None
            yield proc.stdout, 0
        finally:
            if proc.stdout:
                proc.stdout.close()
            proc.wait()
        return

    raise ValueError(f"Formato de compresión no soportado: {comp}")


def flash_raw_iso(
    iso_path: str,
    device_path: str,
    verify: bool = False,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    chunk_size: int = 4 * 1024 * 1024,
) -> dict[str, object]:
    """Write an ISO/IMG/compressed image directly to a removable USB device with ETA."""
    if not os.path.isfile(iso_path):
        raise FileNotFoundError(f"Imagen no encontrada: {iso_path}")
    iso_size = os.path.getsize(iso_path)
    if iso_size <= 0:
        raise ValueError("El archivo de imagen está vacío.")
    comp = detect_compression(iso_path)

    if dry_run:
        if progress_cb:
            progress_cb(15.0, f"[DRY-RUN] Desmontando particiones de {device_path}", 0.0)
            progress_cb(60.0, f"[DRY-RUN] Grabando {os.path.basename(iso_path)} (comp={comp}) • ETA 00:12", 120.0)
            progress_cb(100.0, "[DRY-RUN] Grabación RAW simulada correctamente.", 120.0)
        return {"mode": "dd", "dry_run": True, "bytes_written": iso_size, "compression": comp, "verified": verify}

    dev = validate_target_device(device_path)
    if comp == "none" and dev.size_bytes < iso_size:
        raise ValueError(
            f"La imagen ({format_bytes(iso_size)}) es mayor que el USB ({format_bytes(dev.size_bytes)})."
        )
    unmount_device_partitions(device_path, dry_run=False)

    if progress_cb:
        msg = f"Descomprimiendo ({comp}) y escribiendo en {device_path}..." if comp != "none" else f"Escribiendo en {device_path}..."
        progress_cb(2.0, msg, 0.0)

    src_hasher = hashlib.sha256() if verify else None
    written = 0
    started = time.monotonic()
    last_emit = started

    with open_decompressed_image_stream(iso_path) as (src, expected_total), open(device_path, "wb", buffering=0) as dst:
        while True:
            chunk = src.read(chunk_size)  # type: ignore[attr-defined]
            if not chunk:
                break
            dst.write(chunk)
            if src_hasher is not None:
                src_hasher.update(chunk)
            written += len(chunk)
            now = time.monotonic()
            if progress_cb and (now - last_emit >= 0.25):
                elapsed = max(now - started, 0.001)
                speed = (written / (1024 * 1024)) / elapsed
                if expected_total > 0:
                    rem_sec = max(0.0, (expected_total - written) / max(written / elapsed, 1.0))
                    pct = (written / expected_total) * (80.0 if verify else 95.0)
                    txt = f"Grabando {format_bytes(written)} / {format_bytes(expected_total)} • ETA {format_eta(rem_sec)}"
                else:
                    pct = 50.0
                    txt = f"Grabando stream {format_bytes(written)} ({speed:.1f} MiB/s)"
                progress_cb(pct, txt, speed)
                last_emit = now
        dst.flush()
        os.fsync(dst.fileno())

    _run(["sync"], dry_run=False)
    if shutil.which("partprobe", path=system_env()["PATH"]):
        subprocess.run(["partprobe", device_path], check=False, env=system_env())

    verified_ok = False
    if verify and src_hasher is not None:
        if progress_cb:
            progress_cb(82.0, "Verificando integridad SHA-256 tras grabar...", 0.0)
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
                if progress_cb and written > 0:
                    rem = max(0.0, (written - read_back) / max(read_back / elapsed, 1.0))
                    pct = 82.0 + (read_back / written) * 17.0
                    progress_cb(pct, f"Verificando {format_bytes(read_back)} / {format_bytes(written)} • ETA {format_eta(rem)}", speed)
        if dst_hasher.hexdigest() != src_hasher.hexdigest():
            raise RuntimeError("Error de verificación SHA-256: el USB no coincide con la imagen.")
        verified_ok = True

    if progress_cb:
        progress_cb(100.0, "USB booteable creado correctamente.", 0.0)
    return {"mode": "dd", "dry_run": False, "bytes_written": written, "compression": comp, "verified": verified_ok}


def flash_multi_usb(
    iso_path: str,
    device_paths: list[str],
    verify: bool = False,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Simultaneously flash an ISO/IMG to multiple removable USB drives in parallel threads."""
    unique_devs = list(dict.fromkeys(d.strip() for d in device_paths if d.strip()))
    if not unique_devs:
        raise ValueError("Debes indicar al menos un USB de destino.")
    if not dry_run:
        for dev in unique_devs:
            validate_target_device(dev)

    lock = threading.Lock()
    per_dev_pct: dict[str, float] = {d: 0.0 for d in unique_devs}

    def _per_dev_cb(dev: str, pct: float, msg: str, speed: float) -> None:
        with lock:
            per_dev_pct[dev] = pct
            avg = sum(per_dev_pct.values()) / len(unique_devs)
            if progress_cb:
                progress_cb(avg, f"[{os.path.basename(dev)}] {msg}", speed)

    results: dict[str, object] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(unique_devs)) as pool:
        futs = {
            pool.submit(
                flash_raw_iso,
                iso_path,
                dev,
                verify=verify,
                progress_cb=lambda p, m, s, d=dev: _per_dev_cb(d, p, m, s),
                dry_run=dry_run,
            ): dev
            for dev in unique_devs
        }
        for fut in concurrent.futures.as_completed(futs):
            dev = futs[fut]
            results[dev] = fut.result()

    if progress_cb:
        progress_cb(100.0, f"Grabación simultánea completada en {len(unique_devs)} USB(s).", 0.0)
    return {"dry_run": dry_run, "targets": unique_devs, "results": results}


def create_linux_persistence_partition(
    device_path: str,
    label: str = "persistence",
    size_mb: int = 0,
    dry_run: bool = False,
) -> dict[str, object]:
    """Create a persistent ext4 partition in trailing free space after a Linux Live ISO."""
    clean_lbl = "".join(ch for ch in label if ch.isalnum() or ch in {"_", "-"})[:16] or "persistence"
    if dry_run:
        return {"dry_run": True, "device": device_path, "label": clean_lbl, "size_mb": size_mb}

    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    # Inspect free space via parted -m
    out = subprocess.run(
        ["parted", "-m", "-s", device_path, "unit", "MiB", "print", "free"],
        capture_output=True,
        text=True,
        env=system_env(),
        check=True,
    ).stdout
    free_ranges: list[tuple[float, float]] = []
    for line in out.splitlines():
        cols = line.strip().rstrip(";").split(":")
        if len(cols) >= 5 and cols[4] == "free":
            start_m = float(cols[1].replace("MiB", ""))
            end_m = float(cols[2].replace("MiB", ""))
            if end_m - start_m >= 64.0:
                free_ranges.append((start_m, end_m))
    if not free_ranges:
        raise RuntimeError("No hay espacio libre suficiente (>= 64 MiB) al final del USB para persistencia.")

    start_m, max_end_m = free_ranges[-1]
    end_m = min(max_end_m, start_m + size_mb) if size_mb > 0 else max_end_m
    subprocess.run(
        ["parted", "-s", device_path, "mkpart", "primary", "ext4", f"{int(start_m) + 1}MiB", f"{int(end_m)}MiB"],
        check=True,
        env=system_env(),
    )
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())

    # Find newly created highest partition number
    dev_after = validate_target_device(device_path)
    new_part = dev_after.partitions[-1].path if dev_after.partitions else partition_path(device_path, 3)
    subprocess.run(["mkfs.ext4", "-F", "-L", clean_lbl, new_part], check=True, env=system_env())

    with tempfile.TemporaryDirectory(prefix="androfus-pers-") as mnt:
        subprocess.run(["mount", new_part, mnt], check=True, env=system_env())
        try:
            with open(os.path.join(mnt, "persistence.conf"), "w", encoding="utf-8") as fh:
                fh.write("/ union\n")
            subprocess.run(["sync"], check=False, env=system_env())
        finally:
            subprocess.run(["umount", mnt], check=False, env=system_env())

    return {"dry_run": False, "device": device_path, "partition": new_part, "label": clean_lbl}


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
            (65.0, f"[DRY-RUN] Extrayendo {info.filename} (split WIM: {info.has_large_wim}) • ETA 00:45"),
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

            for root, _dirs, files in os.walk(iso_mnt):
                rel_root = os.path.relpath(root, iso_mnt)
                dst_root = usb_mnt if rel_root == "." else os.path.join(usb_mnt, rel_root)
                os.makedirs(dst_root, exist_ok=True)
                for fname in files:
                    src_file = os.path.join(root, fname)
                    rel_file = os.path.normpath(os.path.join(rel_root, fname))
                    if use_fat32_split and rel_file.lower() == wim_rel:
                        continue
                    dst_file = os.path.join(dst_root, fname)
                    shutil.copy2(src_file, dst_file)
                    copied_bytes += os.path.getsize(src_file)
                    if progress_cb and info.size_bytes > 0:
                        elapsed = max(time.monotonic() - started, 0.001)
                        speed = (copied_bytes / (1024 * 1024)) / elapsed
                        rem = max(0.0, (info.size_bytes - copied_bytes) / max(copied_bytes / elapsed, 1.0))
                        pct = min(78.0, 30.0 + (copied_bytes / info.size_bytes) * 48.0)
                        progress_cb(pct, f"Copiando {rel_file} • ETA {format_eta(rem)}", speed)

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
                    for folder in ("efi", "boot"):
                        src_sub = os.path.join(iso_mnt, folder)
                        if os.path.isdir(src_sub):
                            shutil.copytree(src_sub, os.path.join(efi_mnt, folder), dirs_exist_ok=True)
                finally:
                    subprocess.run(["umount", efi_mnt], check=False, env=system_env())

            if win11_bypass:
                if progress_cb:
                    progress_cb(92.0, "Aplicando autounattend.xml (bypass TPM/RAM/SecureBoot/NRO)...", 0.0)
                with open(os.path.join(usb_mnt, "autounattend.xml"), "w", encoding="utf-8") as fh:
                    fh.write(build_win11_autounattend_xml())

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
