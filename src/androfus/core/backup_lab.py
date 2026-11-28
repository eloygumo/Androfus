"""Cloning & Backup Lab: USB-to-USB, Error-Tolerant Resumable Clone, Incremental Backup & PTable Backup."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from typing import Callable

from androfus.core.disks import (
    format_bytes,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)

ProgressCallback = Callable[[float, str, float], None]


def clone_usb_to_usb(
    src_device: str,
    dst_device: str,
    verify: bool = False,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
    chunk_size: int = 4 * 1024 * 1024,
) -> dict[str, object]:
    """Clone one removable USB drive directly onto another removable USB drive."""
    if os.path.realpath(src_device) == os.path.realpath(dst_device):
        raise ValueError("El USB de origen y destino no pueden ser el mismo dispositivo.")

    if dry_run:
        if progress_cb:
            progress_cb(50.0, f"[DRY-RUN] Clonando {src_device} -> {dst_device}", 95.0)
            progress_cb(100.0, "[DRY-RUN] Clonado USB a USB simulado.", 95.0)
        return {"dry_run": True, "src": src_device, "dst": dst_device, "verified": verify}

    s_dev = validate_target_device(src_device)
    d_dev = validate_target_device(dst_device)
    if d_dev.size_bytes < s_dev.size_bytes:
        raise ValueError("El USB de destino es más pequeño que el de origen.")

    unmount_device_partitions(src_device)
    unmount_device_partitions(dst_device)

    total = s_dev.size_bytes
    copied = 0
    started = time.monotonic()
    src_hash = hashlib.sha256() if verify else None

    with open(src_device, "rb", buffering=0) as src, open(dst_device, "wb", buffering=0) as dst:
        while copied < total:
            buf = src.read(min(chunk_size, total - copied))
            if not buf:
                break
            dst.write(buf)
            if src_hash is not None:
                src_hash.update(buf)
            copied += len(buf)
            if progress_cb:
                el = max(time.monotonic() - started, 0.001)
                spd = (copied / (1024 * 1024)) / el
                progress_cb((copied / total) * (82.0 if verify else 98.0), f"Clonando {format_bytes(copied)} / {format_bytes(total)}", spd)
        dst.flush()
        os.fsync(dst.fileno())

    verified_ok = False
    if verify and src_hash is not None:
        dst_hash = hashlib.sha256()
        checked = 0
        with open(dst_device, "rb", buffering=0) as chk:
            while checked < copied:
                buf = chk.read(min(chunk_size, copied - checked))
                if not buf:
                    break
                dst_hash.update(buf)
                checked += len(buf)
        if dst_hash.hexdigest() != src_hash.hexdigest():
            raise RuntimeError("Fallo de verificación SHA-256 tras clonar USB a USB.")
        verified_ok = True

    if progress_cb:
        progress_cb(100.0, f"Clonado USB->USB completado ({format_bytes(copied)}).", 0.0)
    return {"dry_run": False, "src": src_device, "dst": dst_device, "bytes_cloned": copied, "verified": verified_ok}


def clone_with_error_recovery(
    src_path: str,
    dst_path: str,
    map_file: str,
    block_size: int = 65536,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Fault-tolerant resumable clone: recovers from read errors and resumes via `.map` state."""
    if dry_run:
        return {"dry_run": True, "src": src_path, "dst": dst_path, "map_file": map_file, "resumed": os.path.isfile(map_file)}

    if src_path.startswith("/dev/"):
        dev = validate_target_device(src_path)
        total = dev.size_bytes
    else:
        if not os.path.isfile(src_path):
            raise FileNotFoundError(f"Origen no encontrado: {src_path}")
        total = os.path.getsize(src_path)

    state = {"offset": 0, "bad_blocks": 0, "total": total}
    if os.path.isfile(map_file):
        try:
            with open(map_file, "r", encoding="utf-8") as mf:
                loaded = json.load(mf)
            if isinstance(loaded, dict):
                state.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass

    offset = int(state.get("offset", 0))
    bad_blocks = int(state.get("bad_blocks", 0))
    resumed = offset > 0

    mode = "r+b" if os.path.exists(dst_path) and offset > 0 else "wb"
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    with open(src_path, "rb") as src, open(dst_path, mode) as dst:
        src.seek(offset)
        dst.seek(offset)
        while offset < total:
            to_read = min(block_size, total - offset)
            try:
                src.seek(offset)
                buf = src.read(to_read)
                if not buf:
                    break
            except OSError:
                bad_blocks += 1
                buf = b"\x00" * to_read
            dst.seek(offset)
            dst.write(buf)
            offset += len(buf)
            with open(map_file, "w", encoding="utf-8") as mf:
                json.dump({"offset": offset, "bad_blocks": bad_blocks, "total": total}, mf)
            if progress_cb and total > 0:
                progress_cb((offset / total) * 100.0, f"Rescate {format_bytes(offset)} / {format_bytes(total)} (errores={bad_blocks})", 0.0)
        dst.flush()
        os.fsync(dst.fileno())

    return {
        "dry_run": False,
        "resumed": resumed,
        "bytes_cloned": offset,
        "bad_blocks": bad_blocks,
        "output": dst_path,
        "map_file": map_file,
    }


def incremental_file_backup(
    src_dir: str,
    dst_dir: str,
    progress_cb: ProgressCallback | None = None,
) -> dict[str, object]:
    """Perform an incremental file backup from `src_dir` to `dst_dir` using rsync or fallback."""
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"Carpeta origen no encontrada: {src_dir}")
    os.makedirs(dst_dir, exist_ok=True)

    rsync_bin = shutil.which("rsync", path=system_env()["PATH"])
    if rsync_bin:
        if progress_cb:
            progress_cb(30.0, "Sincronizando copia incremental con rsync...", 0.0)
        proc = subprocess.run(
            [rsync_bin, "-a", "--stats", os.path.join(src_dir, ""), dst_dir],
            capture_output=True,
            text=True,
            env=system_env(),
            check=True,
        )
        if progress_cb:
            progress_cb(100.0, "Copia incremental rsync completada.", 0.0)
        return {"engine": "rsync", "src": src_dir, "dst": dst_dir, "stats": proc.stdout.strip()}

    copied = 0
    skipped = 0
    for root, _dirs, files in os.walk(src_dir):
        rel = os.path.relpath(root, src_dir)
        out_root = dst_dir if rel == "." else os.path.join(dst_dir, rel)
        os.makedirs(out_root, exist_ok=True)
        for fname in files:
            s_file = os.path.join(root, fname)
            d_file = os.path.join(out_root, fname)
            if os.path.exists(d_file):
                s_st = os.stat(s_file)
                d_st = os.stat(d_file)
                if int(s_st.st_size) == int(d_st.st_size) and int(s_st.st_mtime) <= int(d_st.st_mtime):
                    skipped += 1
                    continue
            shutil.copy2(s_file, d_file)
            copied += 1
    if progress_cb:
        progress_cb(100.0, f"Copia incremental: {copied} copiados, {skipped} sin cambios.", 0.0)
    return {"engine": "python", "copied": copied, "skipped": skipped, "src": src_dir, "dst": dst_dir}


def backup_partition_table(device_path: str, out_file: str, dry_run: bool = False) -> dict[str, object]:
    """Dump partition table layout via `sfdisk -d`."""
    if dry_run:
        return {"dry_run": True, "device": device_path, "output": out_file}
    validate_target_device(device_path)
    proc = subprocess.run(["sfdisk", "-d", device_path], capture_output=True, text=True, env=system_env(), check=True)
    with open(out_file, "w", encoding="utf-8") as fh:
        fh.write(proc.stdout)
    return {"dry_run": False, "device": device_path, "output": out_file}


def restore_partition_table(device_path: str, in_file: str, dry_run: bool = False) -> dict[str, object]:
    """Restore a partition table dump previously created with `sfdisk -d`."""
    if not os.path.isfile(in_file):
        raise FileNotFoundError(f"Backup de tabla no encontrado: {in_file}")
    if dry_run:
        return {"dry_run": True, "device": device_path, "input": in_file}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    with open(in_file, "r", encoding="utf-8") as fh:
        dump = fh.read()
    subprocess.run(["sfdisk", device_path], input=dump, text=True, env=system_env(), check=True)
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "input": in_file}
