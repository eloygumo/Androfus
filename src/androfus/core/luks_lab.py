"""LUKS2 Encrypted USB Volume Manager via `cryptsetup` (strictly USB-guarded)."""

from __future__ import annotations

import os
import shutil
import subprocess

from androfus.core.disks import (
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)


def is_luks_available() -> bool:
    return bool(shutil.which("cryptsetup", path=system_env()["PATH"]))


def luks_status(part_path: str) -> dict[str, object]:
    cset = shutil.which("cryptsetup", path=system_env()["PATH"])
    if not cset:
        return {"available": False, "is_luks": False, "detail": "cryptsetup no instalado (sudo apt install cryptsetup)"}
    is_luks = subprocess.run([cset, "isLuks", part_path], env=system_env()).returncode == 0
    dump = ""
    if is_luks:
        dump = subprocess.run([cset, "luksDump", part_path], capture_output=True, text=True, env=system_env()).stdout
    return {"available": True, "is_luks": is_luks, "detail": dump[:1000]}


def luks_format_partition(
    device_path: str,
    passphrase: str,
    part_num: int = 1,
    fs: str = "ext4",
    label: str = "ANDROFUS_LUKS",
    dry_run: bool = False,
) -> dict[str, object]:
    """Encrypt a USB partition with LUKS2 (AES-XTS-512 + Argon2id) and format inner FS."""
    if not passphrase:
        raise ValueError("La contraseña LUKS no puede estar vacía.")
    if dry_run:
        return {"dry_run": True, "device": device_path, "part": part_num, "fs": fs, "label": label}

    cset = shutil.which("cryptsetup", path=system_env()["PATH"])
    if not cset:
        raise FileNotFoundError("Instala 'cryptsetup' para cifrado LUKS2: sudo apt install cryptsetup")

    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    part_dev = partition_path(device_path, part_num)
    mapper = f"androfus_luks_{os.getpid()}"

    subprocess.run(
        [
            cset, "luksFormat", "--type", "luks2", "--cipher", "aes-xts-plain64",
            "--key-size", "512", "--pbkdf", "argon2id", "--batch-mode", part_dev, "-",
        ],
        input=passphrase,
        text=True,
        check=True,
        env=system_env(),
    )
    subprocess.run([cset, "open", part_dev, mapper, "-"], input=passphrase, text=True, check=True, env=system_env())
    try:
        mapped = f"/dev/mapper/{mapper}"
        if fs == "exfat":
            subprocess.run(["mkfs.exfat", "-L", label[:11], mapped], check=True, env=system_env())
        elif fs == "fat32":
            subprocess.run(["mkfs.fat", "-F", "32", "-n", label[:11], mapped], check=True, env=system_env())
        else:
            subprocess.run(["mkfs.ext4", "-F", "-L", label[:16], mapped], check=True, env=system_env())
    finally:
        subprocess.run([cset, "close", mapper], check=False, env=system_env())
    return {"dry_run": False, "partition": part_dev, "cipher": "LUKS2 aes-xts-plain64 argon2id", "fs": fs}


def luks_open_partition(
    device_path: str,
    part_num: int,
    mapper_name: str,
    passphrase: str,
    dry_run: bool = False,
) -> dict[str, object]:
    clean_map = "".join(ch for ch in mapper_name if ch.isalnum() or ch in {"_", "-"}) or "androfus_vol"
    if dry_run:
        return {"dry_run": True, "mapper": f"/dev/mapper/{clean_map}"}
    cset = shutil.which("cryptsetup", path=system_env()["PATH"])
    if not cset:
        raise FileNotFoundError("Falta cryptsetup.")
    validate_target_device(device_path)
    part_dev = partition_path(device_path, part_num)
    subprocess.run([cset, "open", part_dev, clean_map, "-"], input=passphrase, text=True, check=True, env=system_env())
    return {"dry_run": False, "mapper": f"/dev/mapper/{clean_map}"}


def luks_close_volume(mapper_name: str, dry_run: bool = False) -> dict[str, object]:
    clean_map = "".join(ch for ch in mapper_name if ch.isalnum() or ch in {"_", "-"}) or "androfus_vol"
    if dry_run:
        return {"dry_run": True, "closed": clean_map}
    cset = shutil.which("cryptsetup", path=system_env()["PATH"])
    if not cset:
        raise FileNotFoundError("Falta cryptsetup.")
    subprocess.run([cset, "close", clean_map], check=True, env=system_env())
    return {"dry_run": False, "closed": clean_map}
