"""Read-only Ghost Mounter & Image Shrinker / Compressor utilities."""

from __future__ import annotations

import gzip
import lzma
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from androfus.core.disks import format_bytes, system_env, validate_target_device

ProgressCallback = Callable[[float, str, float], None]


@dataclass(frozen=True)
class MountEntry:
    source: str
    target: str
    fstype: str
    options: str


def list_active_mounts(filter_prefix: str | None = "/mnt/androfus") -> list[MountEntry]:
    """Parse `/proc/mounts` for active mounts (optionally filtered by mountpoint prefix)."""
    entries: list[MountEntry] = []
    if not os.path.isfile("/proc/mounts"):
        return entries
    with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) < 4:
                continue
            src, tgt, fstype, opts = parts[0], parts[1], parts[2], parts[3]
            if filter_prefix and not tgt.startswith(filter_prefix):
                continue
            entries.append(MountEntry(source=src, target=tgt, fstype=fstype, options=opts))
    return entries


def mount_read_only(
    source_path: str,
    mountpoint: str,
    loop: bool = False,
    dry_run: bool = False,
) -> dict[str, object]:
    """Mount an ISO/IMG (loop) or removable USB partition strictly in read-only mode."""
    if not dry_run:
        if loop:
            if not os.path.isfile(source_path):
                raise FileNotFoundError(f"Archivo ISO/IMG no encontrado: {source_path}")
        else:
            if not source_path.startswith("/dev/"):
                raise ValueError(f"Origen inválido: {source_path}")
            # Verify parent disk is safe USB/removable (strip trailing digits/pN)
            base_disk = source_path.rstrip("0123456789")
            if base_disk.endswith("p") and base_disk[:-1][-1:].isdigit():
                base_disk = base_disk[:-1]
            validate_target_device(base_disk)

        os.makedirs(mountpoint, exist_ok=True)
        opts = "loop,ro" if loop else "ro"
        subprocess.run(["mount", "-o", opts, source_path, mountpoint], check=True, env=system_env())

    return {"source": source_path, "mountpoint": mountpoint, "loop": loop, "dry_run": dry_run}


def unmount_path(mountpoint: str, dry_run: bool = False) -> dict[str, object]:
    """Unmount a read-only mountpoint cleanly."""
    if not dry_run:
        subprocess.run(["umount", mountpoint], check=True, env=system_env())
    return {"mountpoint": mountpoint, "dry_run": dry_run}


def _find_last_nonzero_offset(path: str, chunk_size: int = 1024 * 1024) -> int:
    total = os.path.getsize(path)
    pos = total
    with open(path, "rb") as fh:
        while pos > 0:
            read_sz = min(chunk_size, pos)
            pos -= read_sz
            fh.seek(pos)
            buf = fh.read(read_sz)
            stripped = buf.rstrip(b"\x00")
            if stripped:
                return pos + len(stripped)
    return 0


def shrink_and_compress_image(
    src_img: str,
    dst_path: str,
    method: str = "zstd",
    progress_cb: ProgressCallback | None = None,
    chunk_size: int = 2 * 1024 * 1024,
) -> dict[str, object]:
    """Compress an `.img`/`.iso` (`zstd`, `xz`, `gzip`) or trim trailing zeros (`trim`)."""
    if not os.path.isfile(src_img):
        raise FileNotFoundError(f"Imagen de origen no encontrada: {src_img}")

    m = method.lower().strip()
    if m not in {"zstd", "xz", "gzip", "trim"}:
        raise ValueError(f"Método no soportado: {method}")

    src_size = os.path.getsize(src_img)
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)

    if m == "trim":
        if progress_cb:
            progress_cb(15.0, "Buscando bloques nulos al final de la imagen...", 0.0)
        trimmed_size = _find_last_nonzero_offset(src_img)
        if trimmed_size == 0:
            trimmed_size = min(src_size, 512)
        if os.path.abspath(src_img) != os.path.abspath(dst_path):
            shutil.copyfile(src_img, dst_path)
        os.truncate(dst_path, trimmed_size)
        dst_size = os.path.getsize(dst_path)
        ratio = (dst_size / src_size * 100.0) if src_size > 0 else 100.0
        if progress_cb:
            progress_cb(100.0, f"Imagen recortada: {format_bytes(src_size)} -> {format_bytes(dst_size)}", 0.0)
        return {
            "method": m,
            "src_size": src_size,
            "dst_size": dst_size,
            "ratio_pct": round(ratio, 2),
            "output": dst_path,
        }

    if m == "zstd" and shutil.which("zstd", path=system_env()["PATH"]):
        if progress_cb:
            progress_cb(20.0, "Comprimiendo con zstd (-T0 -9)...", 0.0)
        subprocess.run(["zstd", "-T0", "-9", "-f", src_img, "-o", dst_path], check=True, env=system_env())
    else:
        started = time.monotonic()
        processed = 0
        opener = gzip.open if m in {"gzip", "zstd"} else lzma.open
        with open(src_img, "rb") as src, opener(dst_path, "wb") as dst:  # type: ignore[call-overload]
            while True:
                buf = src.read(chunk_size)
                if not buf:
                    break
                dst.write(buf)
                processed += len(buf)
                if progress_cb and src_size > 0:
                    elapsed = max(time.monotonic() - started, 0.001)
                    speed = (processed / (1024 * 1024)) / elapsed
                    progress_cb((processed / src_size) * 95.0, f"Comprimiendo ({m.upper()})...", speed)

    dst_size = os.path.getsize(dst_path)
    ratio = (dst_size / src_size * 100.0) if src_size > 0 else 100.0
    if progress_cb:
        progress_cb(100.0, f"Listo ({format_bytes(src_size)} -> {format_bytes(dst_size)}, {ratio:.1f}%)", 0.0)
    return {
        "method": m,
        "src_size": src_size,
        "dst_size": dst_size,
        "ratio_pct": round(ratio, 2),
        "output": dst_path,
    }
