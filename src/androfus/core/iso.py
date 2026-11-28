"""ISO / IMG / Compressed image inspection and streaming cryptographic checksum utilities."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import zipfile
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
    secure_boot_capable: bool = False
    compression: str = "none"  # "none", "gzip", "xz", "zstd", "zip"
    os_family: str = "Generic"


def detect_compression(path: str) -> str:
    low = os.path.basename(path).lower()
    if low.endswith((".gz", ".gzip")):
        return "gzip"
    if low.endswith(".xz"):
        return "xz"
    if low.endswith((".zst", ".zstd")):
        return "zstd"
    if low.endswith(".zip"):
        return "zip"
    return "none"


def _detect_os_family(filename: str, lower_map: dict[str, tuple[str, int]]) -> str:
    low = filename.lower()
    if "windows" in low or "win11" in low or "win10" in low or "sources/install." in "\n".join(lower_map):
        return "Windows 10/11"
    if "ubuntu" in low:
        return "Ubuntu"
    if "mint" in low:
        return "Linux Mint"
    if "debian" in low:
        return "Debian"
    if "kali" in low:
        return "Kali Linux"
    if "tails" in low:
        return "Tails OS"
    if "fedora" in low:
        return "Fedora"
    if "arch" in low or "manjaro" in low or "endeavour" in low:
        return "Arch Linux"
    if "clonezilla" in low:
        return "Clonezilla"
    if "systemrescue" in low or "sysresccd" in low:
        return "SystemRescue"
    if "gparted" in low:
        return "GParted Live"
    return "Linux / RAW"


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
    compression = detect_compression(path)
    stripped_name = filename[:-len(os.path.splitext(filename)[1])] if compression != "none" else filename
    lower_ext = os.path.splitext(stripped_name)[1].lower()
    lower_map = {entry_path.lower(): (entry_path, entry_size) for entry_path, entry_size in entries}
    os_family = _detect_os_family(filename, lower_map)
    secure_boot = any(
        ep in lower_map
        for ep in ("efi/boot/bootx64.efi", "efi/boot/grubx64.efi", "efi/boot/mmx64.efi")
    )

    if lower_ext in {".img", ".raw", ".bin"} or compression in {"xz", "zstd", "gzip"} and lower_ext != ".iso":
        comp_note = f" (comprimida {compression.upper()}: descompresión automática)" if compression != "none" else ""
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="raw_img",
            has_large_wim=False,
            wim_path=None,
            wim_size_bytes=0,
            recommended_mode="dd",
            summary=f"Imagen de disco RAW{comp_note} — Recomendado: Modo DD directo",
            secure_boot_capable=secure_boot,
            compression=compression,
            os_family=os_family,
        )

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
            secure_boot_capable=True if ("efi/boot/bootx64.efi" in lower_map or secure_boot) else False,
            compression=compression,
            os_family="Windows 10/11",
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
            secure_boot_capable=secure_boot,
            compression=compression,
            os_family=os_family,
        )

    if has_linux:
        sb_txt = " • Secure Boot compatible" if secure_boot else ""
        return IsoInfo(
            path=path,
            filename=filename,
            size_bytes=size_bytes,
            kind="linux",
            has_large_wim=False,
            wim_path=None,
            wim_size_bytes=0,
            recommended_mode="dd",
            summary=f"ISO híbrida Linux ({os_family}){sb_txt}",
            secure_boot_capable=secure_boot,
            compression=compression,
            os_family=os_family,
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
        summary=f"Imagen ISO estándar ({os_family}) — Recomendado: Modo DD",
        secure_boot_capable=secure_boot,
        compression=compression,
        os_family=os_family,
    )


def inspect_image(path: str) -> IsoInfo:
    """Inspect an ISO, IMG, or compressed image file."""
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
    elif path.lower().endswith(".zip") and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            entries = [(zi.filename, zi.file_size) for zi in zf.infolist()]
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
