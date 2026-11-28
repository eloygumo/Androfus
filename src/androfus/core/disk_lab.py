"""Disk Lab: USB formatting, read-only bad-sector scanning, and 1:1 IMG cloning."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Callable

from androfus.core.disks import (
    format_bytes,
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)

ProgressCallback = Callable[[float, str, float], None]


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, env=system_env())


def format_usb_disk(
    device_path: str,
    filesystem: str = "exfat",
    scheme: str = "gpt",
    label: str = "ANDROFUS",
    quick: bool = True,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Repartition and format a removable USB drive (FAT32, exFAT, NTFS, or ext4)."""
    fs = filesystem.lower().strip()
    if fs not in {"fat32", "exfat", "ntfs", "ext4"}:
        raise ValueError(f"Sistema de archivos no soportado: {filesystem}")
    sch = scheme.lower().strip()
    if sch not in {"gpt", "mbr"}:
        raise ValueError(f"Esquema de partición inválido: {scheme}")

    max_len = 11 if fs in {"fat32", "exfat"} else 16
    clean_label = "".join(ch for ch in label.upper() if ch.isalnum() or ch in {"_", "-"})[:max_len] or "ANDROFUS"

    if dry_run:
        if progress_cb:
            progress_cb(25.0, f"[DRY-RUN] Limpiando tabla de particiones en {device_path} ({sch.upper()})", 0.0)
            progress_cb(70.0, f"[DRY-RUN] Formateando como {fs.upper()} (etiqueta {clean_label})", 0.0)
            progress_cb(100.0, "[DRY-RUN] Formateo simulado correctamente.", 0.0)
        return {"dry_run": True, "filesystem": fs, "scheme": sch, "label": clean_label}

    validate_target_device(device_path)
    unmount_device_partitions(device_path, dry_run=False)

    if progress_cb:
        progress_cb(10.0, f"Eliminando firmas previas en {device_path}...", 0.0)
    _run(["wipefs", "-a", device_path])

    if not quick:
        if progress_cb:
            progress_cb(20.0, "Limpieza segura inicial (primeros 32 MiB a ceros)...", 0.0)
        with open(device_path, "wb", buffering=0) as fh:
            zero_chunk = b"\x00" * (1024 * 1024)
            for _ in range(32):
                fh.write(zero_chunk)
            fh.flush()
            os.fsync(fh.fileno())

    if progress_cb:
        progress_cb(35.0, f"Creando partición {sch.upper()}...", 0.0)
    parted_table = "gpt" if sch == "gpt" else "msdos"
    _run(["parted", "-s", device_path, "mklabel", parted_table])
    parted_fs = {"fat32": "fat32", "exfat": "ntfs", "ntfs": "ntfs", "ext4": "ext4"}[fs]
    _run(["parted", "-s", device_path, "mkpart", "primary", parted_fs, "1MiB", "100%"])
    _run(["udevadm", "settle"])

    part1 = partition_path(device_path, 1)
    if progress_cb:
        progress_cb(65.0, f"Creando sistema de archivos {fs.upper()} en {part1}...", 0.0)

    if fs == "fat32":
        _run(["mkfs.fat", "-F", "32", "-n", clean_label, part1])
    elif fs == "exfat":
        _run(["mkfs.exfat", "-L", clean_label, part1])
    elif fs == "ntfs":
        flags = ["-Q"] if quick else []
        _run(["mkfs.ntfs", *flags, "-L", clean_label, part1])
    elif fs == "ext4":
        _run(["mkfs.ext4", "-F", "-L", clean_label, part1])

    _run(["sync"])
    if progress_cb:
        progress_cb(100.0, f"Unidad formateada en {fs.upper()} ({clean_label}).", 0.0)
    return {"dry_run": False, "filesystem": fs, "scheme": sch, "label": clean_label, "partition": part1}


def scan_bad_sectors(
    device_path: str,
    max_mb: int = 0,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    block_size: int = 1024 * 1024,
) -> dict[str, object]:
    """Perform a non-destructive read-only block scan to detect bad sectors."""
    if dry_run:
        if progress_cb:
            progress_cb(50.0, f"[DRY-RUN] Escaneando bloques en {device_path}...", 95.0)
            progress_cb(100.0, "[DRY-RUN] Escaneo finalizado: 0 sectores defectuosos.", 95.0)
        return {"dry_run": True, "scanned_bytes": 0, "bad_blocks": 0}

    dev = validate_target_device(device_path)
    target_bytes = min(dev.size_bytes, max_mb * 1024 * 1024) if max_mb > 0 else dev.size_bytes

    scanned = 0
    bad_blocks = 0
    bad_offsets: list[int] = []
    started = time.monotonic()
    last_emit = started

    with open(device_path, "rb", buffering=0) as fh:
        while scanned < target_bytes:
            to_read = min(block_size, target_bytes - scanned)
            try:
                fh.seek(scanned)
                data = fh.read(to_read)
                if not data:
                    break
                scanned += len(data)
            except OSError:
                bad_blocks += 1
                bad_offsets.append(scanned)
                scanned += to_read

            now = time.monotonic()
            if progress_cb and (now - last_emit >= 0.3 or scanned >= target_bytes):
                elapsed = max(now - started, 0.001)
                speed = (scanned / (1024 * 1024)) / elapsed
                pct = (scanned / target_bytes) * 100.0 if target_bytes > 0 else 100.0
                progress_cb(
                    pct,
                    f"Escaneado {format_bytes(scanned)} / {format_bytes(target_bytes)} — Errores: {bad_blocks}",
                    speed,
                )
                last_emit = now

    if progress_cb:
        progress_cb(100.0, f"Escaneo completado. Bloques defectuosos: {bad_blocks}.", 0.0)
    return {
        "dry_run": False,
        "scanned_bytes": scanned,
        "bad_blocks": bad_blocks,
        "bad_offsets": bad_offsets[:50],
    }


def clone_usb_to_image(
    device_path: str,
    output_img: str,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    chunk_size: int = 4 * 1024 * 1024,
) -> dict[str, object]:
    """Create a 1:1 raw backup `.img` from a removable USB drive."""
    if dry_run:
        if progress_cb:
            progress_cb(50.0, f"[DRY-RUN] Clonando {device_path} -> {output_img}", 80.0)
            progress_cb(100.0, "[DRY-RUN] Clonación 1:1 simulada.", 80.0)
        return {"dry_run": True, "output": output_img, "bytes_cloned": 0}

    dev = validate_target_device(device_path)
    unmount_device_partitions(device_path, dry_run=False)
    total = dev.size_bytes
    copied = 0
    started = time.monotonic()
    last_emit = started

    with open(device_path, "rb", buffering=0) as src, open(output_img, "wb") as dst:
        while copied < total:
            buf = src.read(min(chunk_size, total - copied))
            if not buf:
                break
            dst.write(buf)
            copied += len(buf)
            now = time.monotonic()
            if progress_cb and (now - last_emit >= 0.3 or copied >= total):
                elapsed = max(now - started, 0.001)
                speed = (copied / (1024 * 1024)) / elapsed
                pct = (copied / total) * 100.0 if total > 0 else 100.0
                progress_cb(
                    pct,
                    f"Clonando {format_bytes(copied)} / {format_bytes(total)} ({speed:.1f} MiB/s)",
                    speed,
                )
                last_emit = now
        dst.flush()
        os.fsync(dst.fileno())

    if progress_cb:
        progress_cb(100.0, f"Imagen 1:1 guardada en {output_img}.", 0.0)
    return {"dry_run": False, "output": output_img, "bytes_cloned": copied}
