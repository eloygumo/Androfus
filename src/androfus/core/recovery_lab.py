"""Recovery & Repair Lab: File Signature Carving, Lost Partition Scan & FS/GPT/MBR Repair."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass

from androfus.core.disks import partition_path, system_env, unmount_device_partitions, validate_target_device


@dataclass(frozen=True)
class CarvedFile:
    index: int
    kind: str
    ext: str
    offset: int
    size_bytes: int
    preview_hex: str


SIGNATURES: tuple[tuple[str, str, bytes, bytes | None, int], ...] = (
    ("JPEG", ".jpg", b"\xFF\xD8\xFF", b"\xFF\xD9", 10 * 1024 * 1024),
    ("PNG", ".png", b"\x89PNG\r\n\x1a\n", b"IEND\xaeB\x60\x82", 15 * 1024 * 1024),
    ("PDF", ".pdf", b"%PDF-", b"%%EOF", 20 * 1024 * 1024),
    ("ZIP", ".zip", b"PK\x03\x04", None, 4 * 1024 * 1024),
    ("SQLite", ".sqlite", b"SQLite format 3\x00", None, 2 * 1024 * 1024),
    ("ELF", ".elf", b"\x7fELF", None, 2 * 1024 * 1024),
)


def carve_recoverable_files(
    source_path: str,
    max_mb: int = 32,
    output_dir: str | None = None,
) -> list[CarvedFile]:
    """Scan a disk image or USB block device for deleted files by binary header/footer signatures."""
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Origen no encontrado: {source_path}")
    limit = max(1, int(max_mb)) * 1024 * 1024

    with open(source_path, "rb") as fh:
        data = fh.read(limit)

    found: list[CarvedFile] = []
    idx = 1
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    for kind, ext, magic, footer, fallback_max in SIGNATURES:
        pos = 0
        while True:
            start = data.find(magic, pos)
            if start == -1:
                break
            if footer is not None:
                end_pos = data.find(footer, start + len(magic), start + fallback_max)
                end = (end_pos + len(footer)) if end_pos != -1 else min(len(data), start + 65536)
            else:
                end = min(len(data), start + 65536)

            payload = data[start:end]
            preview = payload[:16].hex().upper()
            found.append(
                CarvedFile(
                    index=idx,
                    kind=kind,
                    ext=ext,
                    offset=start,
                    size_bytes=len(payload),
                    preview_hex=preview,
                )
            )
            if output_dir:
                out_file = os.path.join(output_dir, f"recovered_{idx:04d}_{kind.lower()}{ext}")
                with open(out_file, "wb") as out:
                    out.write(payload)
            idx += 1
            pos = start + max(len(magic), len(payload))
            if idx > 500:
                break

    return sorted(found, key=lambda c: c.offset)


def scan_lost_partitions(source_path: str, max_mb: int = 32) -> list[dict[str, object]]:
    """Scan raw sectors for lost FAT32, NTFS, exFAT, ext4, or GPT backup headers."""
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Origen no encontrado: {source_path}")
    limit = max(1, int(max_mb)) * 1024 * 1024
    findings: list[dict[str, object]] = []
    sector_size = 512

    with open(source_path, "rb") as fh:
        data = fh.read(limit)

    for offset in range(0, len(data) - sector_size + 1, sector_size):
        sec = data[offset : offset + sector_size]
        lba = offset // sector_size
        if sec[:8] == b"EFI PART":
            findings.append({"lba": lba, "offset": offset, "type": "GPT Header"})
        elif b"EXFAT   " in sec[:16] and sec[510:512] == b"\x55\xAA":
            findings.append({"lba": lba, "offset": offset, "type": "exFAT Partition"})
        elif b"NTFS    " in sec[:16] and sec[510:512] == b"\x55\xAA":
            findings.append({"lba": lba, "offset": offset, "type": "NTFS Partition"})
        elif b"FAT32   " in sec[:96] and sec[510:512] == b"\x55\xAA":
            findings.append({"lba": lba, "offset": offset, "type": "FAT32 Partition"})
        elif len(data) >= offset + 1082 and data[offset + 1080 : offset + 1082] == b"\x53\xEF":
            findings.append({"lba": lba, "offset": offset, "type": "ext2/3/4 Superblock"})
        if len(findings) >= 100:
            break
    return findings


def repair_filesystem(device_path: str, part_num: int = 1, dry_run: bool = False) -> dict[str, object]:
    """Repair a USB partition's filesystem (`e2fsck -p`, `fsck.fat -a`, `ntfsfix`, etc.)."""
    if dry_run:
        return {"dry_run": True, "device": device_path, "part": part_num}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    part_dev = partition_path(device_path, part_num)
    fstype = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", part_dev], capture_output=True, text=True, env=system_env()).stdout.strip().lower()
    if fstype in {"ext2", "ext3", "ext4"}:
        proc = subprocess.run(["e2fsck", "-p", "-f", part_dev], capture_output=True, text=True, env=system_env())
    elif fstype in {"vfat", "fat16", "fat32"}:
        proc = subprocess.run(["fsck.fat", "-a", part_dev], capture_output=True, text=True, env=system_env())
    elif fstype == "ntfs":
        proc = subprocess.run(["ntfsfix", part_dev], capture_output=True, text=True, env=system_env())
    else:
        proc = subprocess.run(["fsck", "-y", part_dev], capture_output=True, text=True, env=system_env())
    return {"dry_run": False, "partition": part_dev, "fstype": fstype, "code": proc.returncode, "output": (proc.stdout + proc.stderr).strip()}


def repair_gpt_table(device_path: str, dry_run: bool = False) -> dict[str, object]:
    """Attempt GPT backup header recovery using `sgdisk -e`."""
    if dry_run:
        return {"dry_run": True, "device": device_path}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    sgdisk = shutil.which("sgdisk", path=system_env()["PATH"])
    if not sgdisk:
        raise FileNotFoundError("Instala 'gdisk' para reparar cabeceras GPT: sudo apt install gdisk")
    proc = subprocess.run([sgdisk, "-e", device_path], capture_output=True, text=True, env=system_env(), check=True)
    return {"dry_run": False, "device": device_path, "output": proc.stdout.strip()}


def repair_mbr_signature(device_path: str, dry_run: bool = False) -> dict[str, object]:
    """Repair missing 0x55AA MBR signature on sector 0 of a removable USB drive."""
    if dry_run:
        return {"dry_run": True, "device": device_path}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    with open(device_path, "r+b", buffering=0) as fh:
        sec0 = bytearray(fh.read(512))
        if len(sec0) < 512:
            raise RuntimeError("No se pudo leer el sector 0 completo.")
        sec0[510:512] = b"\x55\xAA"
        fh.seek(0)
        fh.write(sec0)
        fh.flush()
        os.fsync(fh.fileno())
    return {"dry_run": False, "device": device_path, "signature_restored": "0x55AA"}


def export_recovery_report(carved: list[CarvedFile], partitions: list[dict], out_path: str) -> str:
    payload = {
        "carved_files": [asdict(c) for c in carved],
        "lost_partitions": partitions,
    }
    if out_path.lower().endswith(".json"):
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
    else:
        lines = [
            "=== ANDROFUS RECOVERY REPORT ===",
            f"Carved files: {len(carved)}",
        ]
        for c in carved:
            lines.append(f"  #{c.index} {c.kind} ({c.size_bytes} B @ offset 0x{c.offset:X})")
        lines.append(f"\nLost partition signatures: {len(partitions)}")
        for p in partitions:
            lines.append(f"  LBA {p['lba']} (0x{p['offset']:X}): {p['type']}")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return out_path
