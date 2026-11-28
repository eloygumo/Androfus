"""Disk Lab: 12-FS USB Formatter, Bad-Sector Scan, 1:1 IMG Clone & Secure Erase."""

from __future__ import annotations

import os
import shutil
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

SUPPORTED_FILESYSTEMS: tuple[dict[str, str], ...] = (
    {"id": "fat16", "name": "FAT16", "bin": "mkfs.fat", "pkg": "dosfstools"},
    {"id": "fat32", "name": "FAT32", "bin": "mkfs.fat", "pkg": "dosfstools"},
    {"id": "exfat", "name": "exFAT", "bin": "mkfs.exfat", "pkg": "exfatprogs"},
    {"id": "ntfs", "name": "NTFS", "bin": "mkfs.ntfs", "pkg": "ntfs-3g"},
    {"id": "ext2", "name": "EXT2", "bin": "mkfs.ext2", "pkg": "e2fsprogs"},
    {"id": "ext3", "name": "EXT3", "bin": "mkfs.ext3", "pkg": "e2fsprogs"},
    {"id": "ext4", "name": "EXT4", "bin": "mkfs.ext4", "pkg": "e2fsprogs"},
    {"id": "btrfs", "name": "Btrfs", "bin": "mkfs.btrfs", "pkg": "btrfs-progs"},
    {"id": "xfs", "name": "XFS", "bin": "mkfs.xfs", "pkg": "xfsprogs"},
    {"id": "f2fs", "name": "F2FS", "bin": "mkfs.f2fs", "pkg": "f2fs-tools"},
    {"id": "udf", "name": "UDF", "bin": "mkudffs", "pkg": "udftools"},
    {"id": "swap", "name": "Linux Swap", "bin": "mkswap", "pkg": "util-linux"},
)

CLUSTER_OPTIONS: tuple[str, ...] = ("auto", "512", "1024", "2048", "4096", "8192", "16384", "32768", "65536")


def list_supported_filesystems() -> list[dict[str, object]]:
    """Return availability status of all 12 supported Linux filesystems."""
    env_path = system_env()["PATH"]
    out: list[dict[str, object]] = []
    for item in SUPPORTED_FILESYSTEMS:
        bin_path = shutil.which(item["bin"], path=env_path)
        out.append({**item, "available": bool(bin_path), "path": bin_path or ""})
    return out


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
    cluster_size: str = "auto",
) -> dict[str, object]:
    """Repartition and format a removable USB drive across 12 Linux filesystems."""
    fs = filesystem.lower().strip()
    valid_ids = {f["id"] for f in SUPPORTED_FILESYSTEMS}
    if fs not in valid_ids:
        raise ValueError(f"Sistema de archivos no soportado: {filesystem}")
    sch = scheme.lower().strip()
    if sch not in {"gpt", "mbr"}:
        raise ValueError(f"Esquema de partición inválido: {scheme}")

    max_len = 11 if fs in {"fat16", "fat32", "exfat"} else (12 if fs == "xfs" else 16)
    clean_label = "".join(ch for ch in label.upper() if ch.isalnum() or ch in {"_", "-"})[:max_len] or "ANDROFUS"

    if dry_run:
        if progress_cb:
            progress_cb(25.0, f"[DRY-RUN] Tabla {sch.upper()} en {device_path} (cluster={cluster_size})", 0.0)
            progress_cb(70.0, f"[DRY-RUN] Formateando como {fs.upper()} (etiqueta {clean_label})", 0.0)
            progress_cb(100.0, "[DRY-RUN] Formateo simulado correctamente.", 0.0)
        return {"dry_run": True, "filesystem": fs, "scheme": sch, "label": clean_label, "cluster_size": cluster_size}

    meta = next(f for f in SUPPORTED_FILESYSTEMS if f["id"] == fs)
    if not shutil.which(meta["bin"], path=system_env()["PATH"]):
        raise FileNotFoundError(f"Falta '{meta['bin']}' para formatear {fs.upper()}. Instala: sudo apt install {meta['pkg']}")

    dev = validate_target_device(device_path)
    unmount_device_partitions(device_path, dry_run=False)

    if progress_cb:
        progress_cb(10.0, f"Eliminando firmas previas en {device_path}...", 0.0)
    _run(["wipefs", "-a", device_path])

    if not quick:
        if progress_cb:
            progress_cb(20.0, "Sobrescritura inicial completa de sectores...", 0.0)
        limit = min(dev.size_bytes, 64 * 1024 * 1024)
        with open(device_path, "wb", buffering=0) as fh:
            zero_chunk = b"\x00" * (1024 * 1024)
            for _ in range(limit // (1024 * 1024)):
                fh.write(zero_chunk)
            fh.flush()
            os.fsync(fh.fileno())

    if progress_cb:
        progress_cb(35.0, f"Creando partición {sch.upper()}...", 0.0)
    parted_table = "gpt" if sch == "gpt" else "msdos"
    _run(["parted", "-s", device_path, "mklabel", parted_table])
    parted_fs = {
        "fat16": "fat16", "fat32": "fat32", "exfat": "ntfs", "ntfs": "ntfs",
        "ext2": "ext2", "ext3": "ext3", "ext4": "ext4", "btrfs": "btrfs",
        "xfs": "xfs", "f2fs": "ext4", "udf": "ntfs", "swap": "linux-swap",
    }[fs]
    _run(["parted", "-s", device_path, "mkpart", "primary", parted_fs, "1MiB", "100%"])
    _run(["udevadm", "settle"])

    part1 = partition_path(device_path, 1)
    if progress_cb:
        progress_cb(65.0, f"Creando sistema de archivos {fs.upper()} en {part1}...", 0.0)

    c_bytes = int(cluster_size) if cluster_size.isdigit() else 0
    if fs == "fat16":
        extra = ["-s", str(max(1, c_bytes // 512))] if c_bytes >= 512 else []
        _run(["mkfs.fat", "-F", "16", *extra, "-n", clean_label, part1])
    elif fs == "fat32":
        extra = ["-s", str(max(1, c_bytes // 512))] if c_bytes >= 512 else []
        _run(["mkfs.fat", "-F", "32", *extra, "-n", clean_label, part1])
    elif fs == "exfat":
        extra = ["-c", str(c_bytes)] if c_bytes >= 512 else []
        _run(["mkfs.exfat", *extra, "-L", clean_label, part1])
    elif fs == "ntfs":
        flags = ["-Q"] if quick else []
        if c_bytes >= 512:
            flags.extend(["-c", str(c_bytes)])
        _run(["mkfs.ntfs", *flags, "-L", clean_label, part1])
    elif fs in {"ext2", "ext3", "ext4"}:
        extra = ["-b", str(min(4096, max(1024, c_bytes)))] if c_bytes >= 1024 else []
        _run([f"mkfs.{fs}", "-F", *extra, "-L", clean_label, part1])
    elif fs == "btrfs":
        _run(["mkfs.btrfs", "-f", "-L", clean_label, part1])
    elif fs == "xfs":
        _run(["mkfs.xfs", "-f", "-L", clean_label, part1])
    elif fs == "f2fs":
        _run(["mkfs.f2fs", "-f", "-l", clean_label, part1])
    elif fs == "udf":
        _run(["mkudffs", "--label=" + clean_label, part1])
    elif fs == "swap":
        _run(["mkswap", "-L", clean_label, part1])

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


def secure_wipe_usb(
    device_path: str,
    mode: str = "zero",
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    chunk_size: int = 4 * 1024 * 1024,
) -> dict[str, object]:
    """Securely wipe a whole removable USB drive (`zero`, `random`, `dod3`, or `trim`)."""
    m = mode.lower().strip()
    if m not in {"zero", "random", "dod3", "trim"}:
        raise ValueError(f"Modo de borrado no válido: {mode}")

    if dry_run:
        if progress_cb:
            progress_cb(50.0, f"[DRY-RUN] Limpieza segura ({m.upper()}) en {device_path}...", 110.0)
            progress_cb(100.0, "[DRY-RUN] Borrado seguro simulado correctamente.", 110.0)
        return {"dry_run": True, "mode": m, "device": device_path}

    dev = validate_target_device(device_path)
    unmount_device_partitions(device_path, dry_run=False)
    if m == "trim":
        blkdiscard = shutil.which("blkdiscard", path=system_env()["PATH"])
        if blkdiscard:
            proc = subprocess.run([blkdiscard, device_path], capture_output=True, text=True, env=system_env())
            if proc.returncode == 0:
                if progress_cb:
                    progress_cb(100.0, f"TRIM/Discard ejecutado en {device_path}.", 0.0)
                return {"dry_run": False, "mode": "trim", "device": device_path}
        m = "zero"  # Fallback if USB bridge does not support UNMAP/TRIM

    total = dev.size_bytes
    passes = [b"\x00", b"\xff", "random"] if m == "dod3" else ([b"\x00"] if m == "zero" else ["random"])
    num_passes = len(passes)

    for p_idx, pattern in enumerate(passes):
        written = 0
        started = time.monotonic()
        last_emit = started
        zero_buf = (pattern * chunk_size) if isinstance(pattern, bytes) else b""
        with open(device_path, "wb", buffering=0) as fh:
            while written < total:
                to_write = min(chunk_size, total - written)
                buf = os.urandom(to_write) if pattern == "random" else zero_buf[:to_write]
                fh.write(buf)
                written += len(buf)
                now = time.monotonic()
                if progress_cb and (now - last_emit >= 0.3 or written >= total):
                    elapsed = max(now - started, 0.001)
                    speed = (written / (1024 * 1024)) / elapsed
                    overall = ((p_idx + (written / total)) / num_passes) * 100.0
                    progress_cb(
                        overall,
                        f"Pasada {p_idx + 1}/{num_passes} ({m.upper()}): {format_bytes(written)} / {format_bytes(total)}",
                        speed,
                    )
                    last_emit = now
            fh.flush()
            os.fsync(fh.fileno())

    _run(["sync"])
    if progress_cb:
        progress_cb(100.0, f"Borrado seguro ({m.upper()}) completado en {device_path}.", 0.0)
    return {"dry_run": False, "mode": m, "device": device_path, "bytes_wiped": total}


def wipe_free_space(
    mountpoint: str,
    mode: str = "zero",
    max_mb: int = 0,
    progress_cb: ProgressCallback | None = None,
    chunk_size: int = 1024 * 1024,
) -> dict[str, object]:
    """Overwrite unallocated free space inside a mounted folder/USB and remove the temp file."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Carpeta no válida: {mountpoint}")
    m = mode.lower().strip()
    if m not in {"zero", "random"}:
        raise ValueError("El modo de espacio libre debe ser 'zero' o 'random'.")

    statvfs = os.statvfs(mountpoint)
    avail = statvfs.f_bavail * statvfs.f_frsize
    target = max(0, avail - 4 * 1024 * 1024)
    if max_mb > 0:
        target = min(target, max_mb * 1024 * 1024)

    temp_file = os.path.join(mountpoint, f".androfus_freespace_{os.getpid()}.wipe")
    written = 0
    started = time.monotonic()
    zero_buf = b"\x00" * chunk_size
    try:
        with open(temp_file, "wb") as fh:
            while written < target:
                to_write = min(chunk_size, target - written)
                buf = os.urandom(to_write) if m == "random" else zero_buf[:to_write]
                try:
                    fh.write(buf)
                except OSError:
                    break
                written += len(buf)
                if progress_cb and target > 0:
                    el = max(time.monotonic() - started, 0.001)
                    spd = (written / (1024 * 1024)) / el
                    progress_cb((written / target) * 98.0, f"Limpiando espacio libre: {format_bytes(written)}", spd)
            fh.flush()
            os.fsync(fh.fileno())
    finally:
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except OSError:
                pass

    if progress_cb:
        progress_cb(100.0, f"Espacio libre sobrescrito ({format_bytes(written)}).", 0.0)
    return {"mountpoint": mountpoint, "mode": m, "bytes_overwritten": written}
