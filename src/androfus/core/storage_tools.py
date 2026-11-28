"""Storage Analyzer, Duplicate Finder, USB Junk Cleaner & Batch Renamer."""

from __future__ import annotations

import hashlib
import os
import shutil
from collections import defaultdict
from dataclasses import dataclass

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "ISOs / Imágenes": {".iso", ".img", ".raw", ".bin", ".wim", ".esd", ".swm"},
    "Vídeos": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv"},
    "Audio": {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".opus"},
    "Documentos": {".pdf", ".txt", ".md", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".json", ".xml"},
    "Comprimidos": {".zip", ".tar", ".gz", ".xz", ".zst", ".7z", ".rar", ".deb", ".rpm"},
    "Imágenes": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp"},
}

JUNK_NAMES = frozenset({
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
    ".Spotlight-V100",
    ".Trashes",
    ".fseventsd",
    "$RECYCLE.BIN",
    "System Volume Information",
})


@dataclass(frozen=True)
class StorageReport:
    root: str
    total_bytes: int
    file_count: int
    dir_count: int
    categories: dict[str, int]
    top_folders: list[tuple[str, int]]
    largest_files: list[tuple[str, int]]


@dataclass(frozen=True)
class DuplicateGroup:
    sha256: str
    size_bytes: int
    paths: tuple[str, ...]


@dataclass(frozen=True)
class RenameOp:
    src: str
    dst: str


def _classify_extension(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    for category, exts in CATEGORY_EXTENSIONS.items():
        if ext in exts:
            return category
    return "Otros"


def analyze_storage(root_path: str) -> StorageReport:
    """Scan `root_path` for category breakdown, largest folders, and largest files."""
    if not os.path.isdir(root_path):
        raise FileNotFoundError(f"Carpeta no encontrada: {root_path}")

    total_bytes = 0
    file_count = 0
    dir_count = 0
    categories: dict[str, int] = defaultdict(int)
    folder_sizes: dict[str, int] = defaultdict(int)
    file_sizes: list[tuple[str, int]] = []

    for current_root, dirs, files in os.walk(root_path):
        dir_count += len(dirs)
        for fname in files:
            full = os.path.join(current_root, fname)
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            file_count += 1
            total_bytes += sz
            categories[_classify_extension(fname)] += sz
            rel_top = os.path.relpath(current_root, root_path).split(os.sep)[0]
            top_key = "(raíz)" if rel_top == "." else rel_top
            folder_sizes[top_key] += sz
            file_sizes.append((full, sz))

    top_folders = sorted(folder_sizes.items(), key=lambda kv: kv[1], reverse=True)[:10]
    largest_files = sorted(file_sizes, key=lambda kv: kv[1], reverse=True)[:15]
    return StorageReport(
        root=root_path,
        total_bytes=total_bytes,
        file_count=file_count,
        dir_count=dir_count,
        categories=dict(sorted(categories.items(), key=lambda kv: kv[1], reverse=True)),
        top_folders=top_folders,
        largest_files=largest_files,
    )


def _sha256_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def find_duplicates(root_path: str, min_size: int = 1) -> tuple[list[DuplicateGroup], int]:
    """Find exact duplicate files using size bucketing + SHA-256 verification."""
    if not os.path.isdir(root_path):
        raise FileNotFoundError(f"Carpeta no encontrada: {root_path}")

    by_size: dict[int, list[str]] = defaultdict(list)
    for current_root, _dirs, files in os.walk(root_path):
        for fname in files:
            full = os.path.join(current_root, fname)
            if os.path.islink(full):
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if sz >= min_size:
                by_size[sz].append(full)

    groups: list[DuplicateGroup] = []
    reclaimable = 0
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_hash: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            try:
                by_hash[_sha256_file(p)].append(p)
            except OSError:
                continue
        for digest, dup_paths in by_hash.items():
            if len(dup_paths) >= 2:
                sorted_paths = tuple(sorted(dup_paths))
                groups.append(DuplicateGroup(sha256=digest, size_bytes=sz, paths=sorted_paths))
                reclaimable += sz * (len(sorted_paths) - 1)

    groups.sort(key=lambda g: g.size_bytes * (len(g.paths) - 1), reverse=True)
    return groups, reclaimable


def delete_files(paths: list[str]) -> tuple[int, list[str]]:
    deleted = 0
    errors: list[str] = []
    for p in paths:
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            elif os.path.exists(p):
                os.remove(p)
            deleted += 1
        except OSError as exc:
            errors.append(f"{p}: {exc}")
    return deleted, errors


def scan_usb_junk(root_path: str) -> list[tuple[str, int]]:
    """Find macOS/Windows metadata junk files & folders on a drive."""
    if not os.path.isdir(root_path):
        raise FileNotFoundError(f"Carpeta no encontrada: {root_path}")

    found: list[tuple[str, int]] = []
    for current_root, dirs, files in os.walk(root_path):
        for d in list(dirs):
            if d in JUNK_NAMES:
                full_d = os.path.join(current_root, d)
                found.append((full_d, 0))
                dirs.remove(d)
        for f in files:
            if f in JUNK_NAMES or f.startswith("._"):
                full_f = os.path.join(current_root, f)
                try:
                    sz = os.path.getsize(full_f)
                except OSError:
                    sz = 0
                found.append((full_f, sz))
    return found


def clean_usb_junk(paths: list[str]) -> tuple[int, list[str]]:
    return delete_files(paths)


def preview_batch_rename(
    directory: str,
    prefix: str = "",
    suffix: str = "",
    find_text: str = "",
    replace_text: str = "",
    case_mode: str = "keep",
    number_seq: bool = False,
) -> list[RenameOp]:
    """Generate a deterministic, collision-safe batch rename plan for files in `directory`."""
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"Carpeta no encontrada: {directory}")

    files = sorted(
        f for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f))
    )
    ops: list[RenameOp] = []
    for idx, fname in enumerate(files, start=1):
        stem, ext = os.path.splitext(fname)
        new_stem = stem
        if find_text:
            new_stem = new_stem.replace(find_text, replace_text)
        if case_mode == "lower":
            new_stem = new_stem.lower()
            ext = ext.lower()
        elif case_mode == "upper":
            new_stem = new_stem.upper()
        elif case_mode == "title":
            new_stem = new_stem.title()
        seq = f"_{idx:03d}" if number_seq else ""
        new_name = f"{prefix}{new_stem}{seq}{suffix}{ext}"
        if new_name != fname:
            ops.append(RenameOp(src=os.path.join(directory, fname), dst=os.path.join(directory, new_name)))
    return ops


def apply_batch_rename(plan: list[RenameOp]) -> tuple[int, list[str]]:
    renamed = 0
    errors: list[str] = []
    for op in plan:
        try:
            if os.path.exists(op.dst):
                errors.append(f"Ya existe el destino: {os.path.basename(op.dst)}")
                continue
            os.rename(op.src, op.dst)
            renamed += 1
        except OSError as exc:
            errors.append(f"{os.path.basename(op.src)}: {exc}")
    return renamed, errors
