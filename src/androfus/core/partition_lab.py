"""Full GParted-style Partition Manager for removable USB drives (strictly USB-guarded)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field
from typing import Callable

from androfus.core.disks import (
    BlockDevice,
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)


@dataclass(frozen=True)
class PartitionSegment:
    number: int | None  # None for unallocated space
    path: str
    start_bytes: int
    end_bytes: int
    size_bytes: int
    fstype: str
    label: str
    uuid_str: str
    flags: str
    mountpoints: tuple[str, ...] = field(default_factory=tuple)
    is_free: bool = False


@dataclass(frozen=True)
class DiskPartitionTableReport:
    device: BlockDevice
    table_type: str
    segments: tuple[PartitionSegment, ...]
    raw_summary: str


def parse_parted_free_output(output: str, lsblk_parts: dict[str, dict] | None = None) -> tuple[str, list[PartitionSegment]]:
    """Parse `parted -m <dev> unit B print free` output into structured segments + unallocated space."""
    table_type = "unknown"
    segments: list[PartitionSegment] = []
    lsblk_map = lsblk_parts or {}

    for line in output.splitlines():
        stripped = line.strip().rstrip(";")
        if not stripped or stripped.startswith("BYT"):
            continue
        cols = stripped.split(":")
        if cols[0].startswith("/dev/") and len(cols) >= 6:
            table_type = cols[5].upper()
            continue
        if len(cols) < 5 or not cols[1].endswith("B"):
            continue
        try:
            start_b = int(cols[1][:-1])
            end_b = int(cols[2][:-1])
            size_b = int(cols[3][:-1])
        except ValueError:
            continue

        if cols[4] == "free":
            if size_b >= 1024 * 1024:
                segments.append(
                    PartitionSegment(
                        number=None,
                        path="unallocated",
                        start_bytes=start_b,
                        end_bytes=end_b,
                        size_bytes=size_b,
                        fstype="unallocated",
                        label="Sin asignar",
                        uuid_str="",
                        flags="",
                        is_free=True,
                    )
                )
            continue

        if cols[0].isdigit():
            num = int(cols[0])
            fstype = cols[4] or "-"
            flags = cols[6] if len(cols) > 6 else ""
            extra = lsblk_map.get(str(num), {})
            segments.append(
                PartitionSegment(
                    number=num,
                    path=str(extra.get("path") or f"part{num}"),
                    start_bytes=start_b,
                    end_bytes=end_b,
                    size_bytes=size_b,
                    fstype=str(extra.get("fstype") or fstype),
                    label=str(extra.get("label") or ""),
                    uuid_str=str(extra.get("uuid") or ""),
                    flags=flags,
                    mountpoints=tuple(extra.get("mountpoints") or ()),
                    is_free=False,
                )
            )
    return table_type, segments


def inspect_disk_partitions(device_path: str) -> DiskPartitionTableReport:
    """Read-only inspection of partition layout & unallocated gaps for a USB drive."""
    dev = validate_target_device(device_path)
    lsblk_map: dict[str, dict] = {}
    table_type = "unknown"

    proc_lsblk = subprocess.run(
        ["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,PTTYPE,FSTYPE,LABEL,UUID,MOUNTPOINTS", device_path],
        capture_output=True,
        text=True,
        env=system_env(),
    )
    if proc_lsblk.returncode == 0 and proc_lsblk.stdout.strip():
        try:
            payload = json.loads(proc_lsblk.stdout)
            bdevs = payload.get("blockdevices") or []
            if bdevs:
                node = bdevs[0]
                table_type = str(node.get("pttype") or "none").upper()
                for idx, child in enumerate(node.get("children") or [], start=1):
                    cname = str(child.get("path") or child.get("name"))
                    # Extract trailing partition number
                    num_str = "".join(ch for ch in cname.rsplit("/", 1)[-1] if ch.isdigit()) or str(idx)
                    lsblk_map[num_str] = {
                        "path": cname,
                        "fstype": child.get("fstype") or "",
                        "label": child.get("label") or "",
                        "uuid": child.get("uuid") or "",
                        "mountpoints": [m for m in (child.get("mountpoints") or []) if m],
                    }
        except json.JSONDecodeError:
            pass

    segments: list[PartitionSegment] = []
    proc_parted = subprocess.run(
        ["parted", "-m", "-s", device_path, "unit", "B", "print", "free"],
        capture_output=True,
        text=True,
        env=system_env(),
    )
    if proc_parted.returncode == 0 and proc_parted.stdout.strip():
        pt, segments = parse_parted_free_output(proc_parted.stdout, lsblk_map)
        if pt != "UNKNOWN":
            table_type = pt

    summary_lines: list[str] = []
    for seg in segments:
        if seg.is_free:
            summary_lines.append(f"[Sin asignar]  {seg.size_bytes // (1024*1024)} MiB")
        else:
            summary_lines.append(
                f"{seg.path}  [{seg.fstype}]  {seg.size_bytes // (1024*1024)} MiB  "
                f"Label={seg.label or '-'}  UUID={seg.uuid_str or '-'}  Flags={seg.flags or '-'}"
            )

    return DiskPartitionTableReport(
        device=dev,
        table_type=table_type,
        segments=tuple(segments),
        raw_summary="\n".join(summary_lines) if summary_lines else "Sin particiones detectadas.",
    )


def validate_partition_fs(part_path: str) -> tuple[bool, str]:
    """Run read-only filesystem metadata checks via blkid/fsck -N."""
    if not part_path.startswith("/dev/"):
        return False, f"Ruta de partición inválida: {part_path}"
    blkid = subprocess.run(["blkid", part_path], capture_output=True, text=True, env=system_env())
    info = blkid.stdout.strip() or blkid.stderr.strip() or "Sin metadatos blkid"
    fsck = subprocess.run(["fsck", "-N", part_path], capture_output=True, text=True, env=system_env())
    detail = "\n".join(x for x in (info, fsck.stdout.strip()) if x)
    return blkid.returncode == 0, detail


def create_partition_table(device_path: str, scheme: str = "gpt", dry_run: bool = False) -> dict[str, object]:
    sch = scheme.lower().strip()
    if sch not in {"gpt", "mbr"}:
        raise ValueError("El esquema debe ser 'gpt' o 'mbr'.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "scheme": sch}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    parted_table = "gpt" if sch == "gpt" else "msdos"
    subprocess.run(["wipefs", "-a", device_path], check=True, env=system_env())
    subprocess.run(["parted", "-s", device_path, "mklabel", parted_table], check=True, env=system_env())
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "scheme": sch}


def add_partition(
    device_path: str,
    fs: str = "fat32",
    start: str = "1MiB",
    end: str = "100%",
    align: str = "optimal",
    dry_run: bool = False,
) -> dict[str, object]:
    fs_low = fs.lower().strip()
    if dry_run:
        return {"dry_run": True, "device": device_path, "fs": fs_low, "start": start, "end": end, "align": align}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    parted_fs = {
        "fat16": "fat16", "fat32": "fat32", "exfat": "ntfs", "ntfs": "ntfs",
        "ext2": "ext2", "ext3": "ext3", "ext4": "ext4", "btrfs": "btrfs",
        "xfs": "xfs", "f2fs": "ext4", "udf": "ntfs", "swap": "linux-swap",
    }.get(fs_low, "ext4")
    subprocess.run(
        ["parted", "-a", align, "-s", device_path, "mkpart", "primary", parted_fs, start, end],
        check=True,
        env=system_env(),
    )
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "fs": fs_low, "start": start, "end": end}


def delete_partition(device_path: str, number: int, dry_run: bool = False) -> dict[str, object]:
    if number < 1 or number > 128:
        raise ValueError("Número de partición inválido.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "deleted": number}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    subprocess.run(["parted", "-s", device_path, "rm", str(number)], check=True, env=system_env())
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "deleted": number}


def resize_partition(device_path: str, number: int, new_end: str, dry_run: bool = False) -> dict[str, object]:
    if number < 1 or number > 128:
        raise ValueError("Número de partición inválido.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "number": number, "new_end": new_end}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    part_dev = partition_path(device_path, number)
    subprocess.run(["parted", "-s", device_path, "resizepart", str(number), new_end], check=True, env=system_env())
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    blkid = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", part_dev], capture_output=True, text=True, env=system_env())
    fstype = blkid.stdout.strip().lower()
    if fstype in {"ext2", "ext3", "ext4"} and shutil.which("resize2fs", path=system_env()["PATH"]):
        subprocess.run(["e2fsck", "-f", "-y", part_dev], check=False, env=system_env())
        subprocess.run(["resize2fs", part_dev], check=True, env=system_env())
    elif fstype == "ntfs" and shutil.which("ntfsresize", path=system_env()["PATH"]):
        subprocess.run(["ntfsresize", "-f", part_dev], check=True, env=system_env())
    return {"dry_run": False, "device": device_path, "number": number, "new_end": new_end, "fstype": fstype}


def set_partition_label(device_path: str, number: int, new_label: str, dry_run: bool = False) -> dict[str, object]:
    if dry_run:
        return {"dry_run": True, "device": device_path, "number": number, "label": new_label}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    part_dev = partition_path(device_path, number)
    fstype = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", part_dev], capture_output=True, text=True, env=system_env()).stdout.strip().lower()
    if fstype in {"vfat", "fat16", "fat32"}:
        subprocess.run(["fatlabel", part_dev, new_label[:11]], check=True, env=system_env())
    elif fstype == "exfat":
        subprocess.run(["exfatlabel", part_dev, new_label[:11]], check=True, env=system_env())
    elif fstype == "ntfs":
        subprocess.run(["ntfslabel", part_dev, new_label[:32]], check=True, env=system_env())
    elif fstype in {"ext2", "ext3", "ext4"}:
        subprocess.run(["e2label", part_dev, new_label[:16]], check=True, env=system_env())
    elif fstype == "btrfs":
        subprocess.run(["btrfs", "filesystem", "label", part_dev, new_label[:255]], check=True, env=system_env())
    elif fstype == "xfs":
        subprocess.run(["xfs_admin", "-L", new_label[:12], part_dev], check=True, env=system_env())
    else:
        raise ValueError(f"Cambio de etiqueta no soportado para FS '{fstype or 'desconocido'}'.")
    return {"dry_run": False, "partition": part_dev, "label": new_label, "fstype": fstype}


def set_partition_uuid(device_path: str, number: int, new_uuid: str = "", dry_run: bool = False) -> dict[str, object]:
    target_uuid = new_uuid.strip() or str(uuid.uuid4())
    if dry_run:
        return {"dry_run": True, "device": device_path, "number": number, "uuid": target_uuid}
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    part_dev = partition_path(device_path, number)
    fstype = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", part_dev], capture_output=True, text=True, env=system_env()).stdout.strip().lower()
    if fstype in {"ext2", "ext3", "ext4"}:
        subprocess.run(["e2fsck", "-f", "-y", part_dev], check=False, env=system_env())
        subprocess.run(["tune2fs", "-U", target_uuid, part_dev], check=True, env=system_env())
    elif fstype == "xfs":
        subprocess.run(["xfs_admin", "-U", target_uuid, part_dev], check=True, env=system_env())
    else:
        raise ValueError(f"Cambio de UUID soportado en ext2/ext3/ext4/xfs (actual: '{fstype or 'desconocido'}').")
    return {"dry_run": False, "partition": part_dev, "uuid": target_uuid}


def set_partition_flag(device_path: str, number: int, flag: str, state: bool = True, dry_run: bool = False) -> dict[str, object]:
    allowed = {"boot", "esp", "lba", "hidden", "msftdata", "swap", "bios_grub"}
    fl = flag.lower().strip()
    if fl not in allowed:
        raise ValueError(f"Flag inválido: {flag}")
    if dry_run:
        return {"dry_run": True, "device": device_path, "number": number, "flag": fl, "state": state}
    validate_target_device(device_path)
    subprocess.run(["parted", "-s", device_path, "set", str(number), fl, "on" if state else "off"], check=True, env=system_env())
    return {"dry_run": False, "device": device_path, "number": number, "flag": fl, "state": state}


def convert_partition_table(device_path: str, target_scheme: str = "gpt", dry_run: bool = False) -> dict[str, object]:
    sch = target_scheme.lower().strip()
    if sch not in {"gpt", "mbr"}:
        raise ValueError("El destino debe ser 'gpt' o 'mbr'.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "target_scheme": sch}
    dev = validate_target_device(device_path)
    unmount_device_partitions(device_path)
    sgdisk = shutil.which("sgdisk", path=system_env()["PATH"])
    if not sgdisk:
        raise FileNotFoundError("Instala 'gdisk' (sgdisk) para convertir tablas GPT <-> MBR sin pérdida: sudo apt install gdisk")
    if sch == "gpt":
        subprocess.run([sgdisk, "-g", device_path], check=True, env=system_env())
    else:
        if len(dev.partitions) > 4:
            raise ValueError("No es viable convertir a MBR con más de 4 particiones primarias.")
        nums = ":".join(str(i + 1) for i in range(len(dev.partitions)))
        subprocess.run([sgdisk, f"-m={nums}", device_path], check=True, env=system_env())
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "target_scheme": sch}


def copy_partition_block(
    src_device: str,
    src_num: int,
    dst_device: str,
    dst_num: int,
    progress_cb: Callable[[float, str, float], None] | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Block-copy a USB partition onto another USB partition."""
    if dry_run:
        if progress_cb:
            progress_cb(100.0, f"[DRY-RUN] Copia de partición {src_device}#{src_num} -> {dst_device}#{dst_num}", 0.0)
        return {"dry_run": True, "src": f"{src_device}#{src_num}", "dst": f"{dst_device}#{dst_num}"}
    s_dev = validate_target_device(src_device)
    d_dev = validate_target_device(dst_device)
    unmount_device_partitions(src_device)
    unmount_device_partitions(dst_device)
    s_part = s_dev.partitions[src_num - 1]
    d_part = d_dev.partitions[dst_num - 1]
    if d_part.size_bytes < s_part.size_bytes:
        raise ValueError("La partición destino es más pequeña que la de origen.")
    copied = 0
    chunk = 4 * 1024 * 1024
    with open(s_part.path, "rb", buffering=0) as src, open(d_part.path, "wb", buffering=0) as dst:
        while copied < s_part.size_bytes:
            buf = src.read(min(chunk, s_part.size_bytes - copied))
            if not buf:
                break
            dst.write(buf)
            copied += len(buf)
            if progress_cb:
                progress_cb((copied / s_part.size_bytes) * 100.0, f"Copiando partición ({copied // (1024*1024)} MiB)", 0.0)
        dst.flush()
        os.fsync(dst.fileno())
    return {"dry_run": False, "bytes_copied": copied, "src": s_part.path, "dst": d_part.path}
