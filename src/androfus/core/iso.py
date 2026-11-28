"""ISO / IMG inspection and streaming cryptographic checksum utilities."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable

from androfus.core.disks import system_env

FAT32_MAX_FILE_BYTES = 4 * 1024 * 1024 * 1024 - 1  # 4 GiB - 1 byte


@dataclass(frozen=True)
class IsoInfo:
    path: str
    filename: str
    size_bytes: int
    kind: str  # "windows", "linux", "rescue", "raw_img", "unknown"
    has_large_wim: bool
    wim_path: str | None
    wim_size_bytes: int
    recommended_mode: str  # "dd" or "windows"
    summary: str


def _parse_7z_slt(output: str) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []
    current_path: str | None = None
    current_size = 0
    for line in output.splitlines():
        if line.startswith("Path = "):
            if current_path is not None:
                entries.append((current_path, current_size))
            current_path = line[len("Path = "):].strip().replace("\\", "/")
            current_size = 0
        elif line.startswith("Size = "):
            try:
                current_size = int(line[len("Size = "):].strip())
            except ValueError:
                current_size = 0
    if current_path is not None:
        entries.append((current_path, current_size))
    return entries


def classify_iso_entries(
    path: str,
    size_bytes: int,
    entries: list[tuple[str, int]],
) -> IsoInfo:
    filename = os.path.basename(path)
    lower_ext = os.path.splitext(filename)[1].lower()
    if lower_ext in {".img", ".raw", ".bin"}:
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="raw_img",
            has_large_wim=False,
            wim_path=None,
            wim_size_bytes=0,
            recommended_mode="dd",
            summary="Imagen de disco RAW (.img) — Recomendado: Modo DD directo",
        )

    lower_map = {entry_path.lower(): (entry_path, entry_size) for entry_path, entry_size in entries}
    wim_entry = lower_map.get("sources/install.wim") or lower_map.get("sources/install.esd")
    has_boot_wim = "sources/boot.wim" in lower_map
    has_setup_exe = "setup.exe" in lower_map

    if wim_entry or (has_boot_wim and has_setup_exe):
        wim_path = wim_entry[0] if wim_entry else None
        wim_size = wim_entry[1] if wim_entry else 0
        has_large_wim = wim_size > FAT32_MAX_FILE_BYTES
        extra = " (install.wim > 4 GiB: requiere wimsplit o NTFS)" if has_large_wim else ""
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="windows",
            has_large_wim=has_large_wim,
            wim_path=wim_path,
            wim_size_bytes=wim_size,
            recommended_mode="windows",
            summary=f"ISO de Windows detectada{extra}",
        )

    rescue_markers = ("clonezilla", "systemrescue", "sysresccd", "gparted", "hiren", "tails")
    lower_name = filename.lower()
    is_rescue = any(m in lower_name for m in rescue_markers)
    linux_markers = ("casper/", "live/", "isolinux/", "boot/grub/", "arch/", "images/pxeboot/")
    has_linux = any(any(ep.startswith(mk) for mk in linux_markers) for ep in lower_map)

    if is_rescue:
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="rescue",
            has_large_wim=False,
            wim_path=None,
            wim_size_bytes=0,
            recommended_mode="dd",
            summary="Disco de rescate / utilidades — Recomendado: Modo DD o MultiBoot",
        )

    if has_linux:
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="linux",
            has_large_wim=False,
            wim_path=None,
            wim_size_bytes=0,
            recommended_mode="dd",
            summary="ISO híbrida Linux detectada — Recomendado: Modo DD o MultiBoot",
        )

    return IsoInfo(
        path=path,
        filename=filename,
        size_bytes=size_bytes,
        kind="unknown",
        has_large_wim=False,
        wim_path=None,
        wim_size_bytes=0,
        recommended_mode="dd",
        summary="Imagen ISO estándar — Recomendado: Modo DD",
    )


def inspect_image(path: str) -> IsoInfo:
    """Inspect an ISO or IMG file to detect OS type and Windows WIM size."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"No se encuentra el archivo de imagen: {path}")
    size_bytes = os.path.getsize(path)
    entries: list[tuple[str, int]] = []
    seven_z = shutil.which("7z") or shutil.which("7zz")
    if seven_z and path.lower().endswith(".iso"):
        proc = subprocess.run(
            [seven_z, "l", "-slt", path],
            capture_output=True,
            text=True,
            env=system_env(),
            timeout=30,
        )
        if proc.returncode == 0:
            entries = _parse_7z_slt(proc.stdout)
    return classify_iso_entries(path, size_bytes, entries)


def compute_checksum(
    path: str,
    algorithm: str = "sha256",
    progress_cb: Callable[[float, int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    chunk_size: int = 4 * 1024 * 1024,
) -> str:
    """Compute a file checksum (`sha256`, `sha512`, `md5`, `sha1`) with streaming progress."""
    algo = algorithm.lower().strip()
    if algo not in {"sha256", "sha512", "md5", "sha1"}:
        raise ValueError(f"Algoritmo de hash no soportado: {algorithm}")
    total = os.path.getsize(path)
    hasher = hashlib.new(algo)
    processed = 0
    with open(path, "rb") as fh:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Cálculo de hash cancelado por el usuario.")
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            processed += len(chunk)
            if progress_cb is not None:
                pct = (processed / total * 100.0) if total > 0 else 100.0
                progress_cb(pct, processed, total)
    return hasher.hexdigest()
