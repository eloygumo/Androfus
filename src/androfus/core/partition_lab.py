"""Disk Partition Manager & Filesystem Validator (strictly USB-guarded)."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

from androfus.core.disks import (
    BlockDevice,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)


@dataclass(frozen=True)
class DiskPartitionTableReport:
    device: BlockDevice
    table_type: str
    raw_summary: str


def inspect_disk_partitions(device_path: str) -> DiskPartitionTableReport:
    """Read-only inspection of partition layout for a USB drive."""
    dev = validate_target_device(device_path)
    table_type = "unknown"
    summary_lines: list[str] = []

    proc = subprocess.run(
        ["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,PTTYPE,PARTTYPENAME,FSTYPE,LABEL,MOUNTPOINTS", device_path],
        capture_output=True,
        text=True,
        env=system_env(),
    )
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
            bdevs = payload.get("blockdevices") or []
            if bdevs:
                node = bdevs[0]
                table_type = str(node.get("pttype") or "none").upper()
                for child in node.get("children") or []:
                    cname = child.get("path") or child.get("name")
                    cfstype = child.get("fstype") or "-"
                    clabel = child.get("label") or "-"
                    csize = int(child.get("size") or 0)
                    ctype = child.get("parttypename") or "Partition"
                    summary_lines.append(f"{cname}  [{cfstype}]  {csize // (1024*1024)} MiB  {clabel}  ({ctype})")
        except json.JSONDecodeError:
            pass

    return DiskPartitionTableReport(
        device=dev,
        table_type=table_type,
        raw_summary="\n".join(summary_lines) if summary_lines else "Sin particiones detectadas.",
    )


def validate_partition_fs(part_path: str) -> tuple[bool, str]:
    """Run read-only filesystem metadata checks via blkid/fsck -n."""
    if not part_path.startswith("/dev/"):
        return False, f"Ruta de partición inválida: {part_path}"
    blkid = subprocess.run(["blkid", part_path], capture_output=True, text=True, env=system_env())
    info = blkid.stdout.strip() or blkid.stderr.strip() or "Sin metadatos blkid"
    fsck = subprocess.run(["fsck", "-N", part_path], capture_output=True, text=True, env=system_env())
    detail = "\n".join(x for x in (info, fsck.stdout.strip()) if x)
    return blkid.returncode == 0, detail


def create_partition_table(device_path: str, scheme: str = "gpt", dry_run: bool = False) -> dict[str, object]:
    """Create a fresh GPT or MBR (msdos) partition table on a USB drive."""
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
    dry_run: bool = False,
) -> dict[str, object]:
    """Add a new partition to a USB drive using parted."""
    fs_low = fs.lower().strip()
    if fs_low not in {"fat32", "exfat", "ntfs", "ext4"}:
        raise ValueError(f"Tipo de partición no soportado: {fs}")
    if dry_run:
        return {"dry_run": True, "device": device_path, "fs": fs_low, "start": start, "end": end}

    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    parted_fs = {"fat32": "fat32", "exfat": "ntfs", "ntfs": "ntfs", "ext4": "ext4"}[fs_low]
    subprocess.run(
        ["parted", "-s", device_path, "mkpart", "primary", parted_fs, start, end],
        check=True,
        env=system_env(),
    )
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "fs": fs_low, "start": start, "end": end}


def delete_partition(device_path: str, number: int, dry_run: bool = False) -> dict[str, object]:
    """Delete partition `number` (1-based) on a removable USB drive."""
    if number < 1 or number > 128:
        raise ValueError("Número de partición inválido.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "deleted": number}

    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    subprocess.run(["parted", "-s", device_path, "rm", str(number)], check=True, env=system_env())
    subprocess.run(["udevadm", "settle"], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "deleted": number}
