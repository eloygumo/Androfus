"""USB Benchmark Pro & Fake-Capacity Stress Tester."""

from __future__ import annotations

import hashlib
import os
import struct
import time
from dataclasses import dataclass
from typing import Callable

ProgressCallback = Callable[[float, str, float], None]


@dataclass(frozen=True)
class BenchmarkResult:
    mountpoint: str
    test_mb: int
    write_mb_s: float
    read_mb_s: float
    elapsed_sec: float


@dataclass(frozen=True)
class FakeCapacityResult:
    mountpoint: str
    tested_mb: int
    blocks_written: int
    blocks_verified: int
    corrupted_blocks: int
    authentic: bool
    summary: str


def run_usb_benchmark(
    mountpoint: str,
    size_mb: int = 64,
    progress_cb: ProgressCallback | None = None,
) -> BenchmarkResult:
    """Measure sequential synced write speed & read speed on a mounted USB folder."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje o carpeta no válido: {mountpoint}")

    size_clamped = max(4, min(2048, int(size_mb)))
    test_file = os.path.join(mountpoint, f".androfus_bench_{os.getpid()}.tmp")
    block = os.urandom(1024 * 1024)

    t0 = time.monotonic()
    try:
        if progress_cb:
            progress_cb(5.0, f"Escribiendo {size_clamped} MiB secuenciales...", 0.0)
        w_start = time.monotonic()
        with open(test_file, "wb") as fh:
            for idx in range(size_clamped):
                fh.write(block)
                if progress_cb and (idx % 4 == 0 or idx + 1 == size_clamped):
                    el = max(time.monotonic() - w_start, 0.001)
                    spd = (idx + 1) / el
                    progress_cb(5.0 + ((idx + 1) / size_clamped) * 45.0, f"Escritura: {spd:.1f} MiB/s", spd)
            fh.flush()
            os.fsync(fh.fileno())
        write_elapsed = max(time.monotonic() - w_start, 0.001)
        write_mb_s = size_clamped / write_elapsed

        if progress_cb:
            progress_cb(55.0, "Midiendo lectura secuencial...", 0.0)
        r_start = time.monotonic()
        read_bytes = 0
        with open(test_file, "rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                read_bytes += len(chunk)
                if progress_cb:
                    el = max(time.monotonic() - r_start, 0.001)
                    spd = (read_bytes / (1024 * 1024)) / el
                    progress_cb(
                        55.0 + (read_bytes / (size_clamped * 1024 * 1024)) * 44.0,
                        f"Lectura: {spd:.1f} MiB/s",
                        spd,
                    )
        read_elapsed = max(time.monotonic() - r_start, 0.001)
        read_mb_s = (read_bytes / (1024 * 1024)) / read_elapsed
    finally:
        if os.path.exists(test_file):
            try:
                os.remove(test_file)
            except OSError:
                pass

    total_elapsed = time.monotonic() - t0
    if progress_cb:
        progress_cb(100.0, f"Benchmark: W={write_mb_s:.1f} MiB/s | R={read_mb_s:.1f} MiB/s", 0.0)
    return BenchmarkResult(
        mountpoint=mountpoint,
        test_mb=size_clamped,
        write_mb_s=round(write_mb_s, 2),
        read_mb_s=round(read_mb_s, 2),
        elapsed_sec=round(total_elapsed, 2),
    )


def _pattern_block(index: int, size_bytes: int) -> bytes:
    header = struct.pack("<Q", index)
    digest = hashlib.sha256(header + b"ANDROFUS_FAKE_CAP_CHECK").digest()
    repeat_cnt = (size_bytes // len(digest)) + 1
    return (header + (digest * repeat_cnt))[:size_bytes]


def run_fake_capacity_test(
    mountpoint: str,
    size_mb: int = 32,
    block_mb: int = 4,
    progress_cb: ProgressCallback | None = None,
) -> FakeCapacityResult:
    """Write deterministic pattern files and read them back to detect counterfeit USB drives."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje no válido: {mountpoint}")

    total_mb = max(4, min(4096, int(size_mb)))
    step_mb = max(1, min(64, int(block_mb)))
    num_blocks = max(1, total_mb // step_mb)
    block_bytes = step_mb * 1024 * 1024
    test_dir = os.path.join(mountpoint, f".androfus_h2test_{os.getpid()}")
    os.makedirs(test_dir, exist_ok=True)

    corrupted = 0
    verified = 0
    try:
        for idx in range(num_blocks):
            fpath = os.path.join(test_dir, f"blk_{idx:04d}.bin")
            payload = _pattern_block(idx, block_bytes)
            with open(fpath, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            if progress_cb:
                progress_cb(((idx + 1) / num_blocks) * 50.0, f"Escribiendo bloque verificable {idx + 1}/{num_blocks}", 0.0)

        for idx in range(num_blocks):
            fpath = os.path.join(test_dir, f"blk_{idx:04d}.bin")
            expected = _pattern_block(idx, block_bytes)
            with open(fpath, "rb") as fh:
                actual = fh.read()
            if actual == expected:
                verified += 1
            else:
                corrupted += 1
            if progress_cb:
                progress_cb(50.0 + ((idx + 1) / num_blocks) * 50.0, f"Verificando bloque {idx + 1}/{num_blocks}", 0.0)
    finally:
        for fname in os.listdir(test_dir):
            try:
                os.remove(os.path.join(test_dir, fname))
            except OSError:
                pass
        try:
            os.rmdir(test_dir)
        except OSError:
            pass

    authentic = corrupted == 0 and verified == num_blocks
    summary = (
        f"AUTÉNTICO: {verified}/{num_blocks} bloques ({num_blocks * step_mb} MiB) verificados sin wrap-around."
        if authentic
        else f"ALERTA USB FALSO: {corrupted} bloques corruptos o sobrescritos de {num_blocks}."
    )
    if progress_cb:
        progress_cb(100.0, summary, 0.0)
    return FakeCapacityResult(
        mountpoint=mountpoint,
        tested_mb=num_blocks * step_mb,
        blocks_written=num_blocks,
        blocks_verified=verified,
        corrupted_blocks=corrupted,
        authentic=authentic,
        summary=summary,
    )
