"""Hex Sector Viewer & MBR / GPT / Filesystem / ISO9660 signature decoder."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class SectorReadResult:
    source: str
    lba: int
    sector_size: int
    offset_bytes: int
    raw_bytes: bytes
    hex_dump: str
    signatures: tuple[str, ...]


def format_hex_dump(data: bytes, base_offset: int = 0) -> str:
    """Format binary bytes as classic 16-byte offset | hex | ASCII rows."""
    lines: list[str] = []
    for pos in range(0, len(data), 16):
        chunk = data[pos : pos + 16]
        left = " ".join(f"{b:02X}" for b in chunk[:8])
        right = " ".join(f"{b:02X}" for b in chunk[8:])
        hex_col = f"{left:<23}  {right:<23}"
        ascii_col = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
        lines.append(f"{base_offset + pos:08X}  {hex_col}  |{ascii_col}|")
    return "\n".join(lines)


def decode_sector_signatures(data: bytes, lba: int = 0) -> tuple[str, ...]:
    """Identify known boot sector, partition table, and filesystem signatures."""
    found: list[str] = []
    if len(data) >= 512 and data[510:512] == b"\x55\xAA":
        if lba == 0:
            found.append("MBR Boot Signature (0x55AA en offset 0x1FE)")
        else:
            found.append("Boot Sector Signature (0x55AA)")
    if data[:8] == b"EFI PART":
        found.append("GPT Header ('EFI PART')")
    if b"EXFAT   " in data[:16]:
        found.append("exFAT Boot Sector")
    if b"NTFS    " in data[:16]:
        found.append("NTFS Boot Sector")
    if b"FAT32   " in data[:96]:
        found.append("FAT32 Volume Header")
    if len(data) >= 0x43A and data[0x438:0x43A] == b"\x53\xEF":
        found.append("ext2/ext3/ext4 Superblock (0xEF53)")
    if b"CD001" in data[:64]:
        found.append("ISO9660 Primary Descriptor ('CD001')")
    if not found:
        found.append("Sin firma de arranque/FS estándar en este bloque")
    return tuple(found)


def read_file_or_device_sectors(
    path: str,
    lba: int = 0,
    count: int = 1,
    sector_size: int = 512,
) -> SectorReadResult:
    """Read `count` sectors starting at `lba` from a file or readable block device."""
    if lba < 0:
        raise ValueError("LBA debe ser >= 0.")
    if count < 1 or count > 64:
        raise ValueError("La cantidad de sectores debe estar entre 1 y 64.")
    if not os.path.exists(path):
        raise FileNotFoundError(f"Ruta no encontrada: {path}")

    offset = lba * sector_size
    length = count * sector_size
    with open(path, "rb") as fh:
        fh.seek(offset)
        raw = fh.read(length)

    return SectorReadResult(
        source=path,
        lba=lba,
        sector_size=sector_size,
        offset_bytes=offset,
        raw_bytes=raw,
        hex_dump=format_hex_dump(raw, base_offset=offset),
        signatures=decode_sector_signatures(raw, lba=lba),
    )
