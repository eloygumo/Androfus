"""KDiskMark-style USB Benchmark Pro, History, Comparison & Fake-Capacity Stress Tester."""

from __future__ import annotations

import hashlib
import json
import os
import random
import struct
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from androfus.core.config import config_dir_path

ProgressCallback = Callable[[float, str, float], None]


@dataclass(frozen=True)
class BenchmarkResult:
    mountpoint: str
    test_mb: int
    write_mb_s: float
    read_mb_s: float
    elapsed_sec: float


@dataclass(frozen=True)
class FullBenchmarkResult:
    label: str
    mountpoint: str
    test_mb: int
    seq_read_mb_s: float
    seq_write_mb_s: float
    rnd4k_read_mb_s: float
    rnd4k_write_mb_s: float
    rnd4k_read_iops: int
    rnd4k_write_iops: int
    avg_latency_ms: float
    p95_latency_ms: float
    sustained_samples: tuple[float, ...] = field(default_factory=tuple)
    timestamp: str = ""


@dataclass(frozen=True)
class FakeCapacityResult:
    mountpoint: str
    tested_mb: int
    blocks_written: int
    blocks_verified: int
    corrupted_blocks: int
    authentic: bool
    summary: str


def _history_path() -> str:
    return os.path.join(config_dir_path(), "benchmarks.json")


def load_benchmark_history() -> list[dict]:
    try:
        with open(_history_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_benchmark_record(result: FullBenchmarkResult) -> list[dict]:
    history = load_benchmark_history()
    history.insert(0, asdict(result))
    trimmed = history[:50]
    path = _history_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(trimmed, fh, indent=2, ensure_ascii=False)
    except OSError:
        pass
    return trimmed


def compare_benchmarks(rec_a: dict, rec_b: dict) -> str:
    """Return a clean side-by-side comparison summary of two benchmark records."""
    metrics = [
        ("Seq Read (MiB/s)", "seq_read_mb_s"),
        ("Seq Write (MiB/s)", "seq_write_mb_s"),
        ("4K Read (IOPS)", "rnd4k_read_iops"),
        ("4K Write (IOPS)", "rnd4k_write_iops"),
        ("Avg Latency (ms)", "avg_latency_ms"),
    ]
    lines = [f"Comparación: {rec_a.get('label', 'A')}  vs  {rec_b.get('label', 'B')}"]
    for title, key in metrics:
        va = float(rec_a.get(key, 0.0))
        vb = float(rec_b.get(key, 0.0))
        diff = va - vb
        lines.append(f"  {title:<20} {va:>9.2f}  |  {vb:>9.2f}  (Δ {diff:+.2f})")
    return "\n".join(lines)


def run_usb_benchmark(
    mountpoint: str,
    size_mb: int = 64,
    progress_cb: ProgressCallback | None = None,
) -> BenchmarkResult:
    """Measure sequential synced write & read speed on a mounted USB folder."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje o carpeta no válido: {mountpoint}")

    size_clamped = max(4, min(2048, int(size_mb)))
    test_file = os.path.join(mountpoint, f".androfus_bench_{os.getpid()}.tmp")
    block = os.urandom(1024 * 1024)
    t0 = time.monotonic()

    try:
        w_start = time.monotonic()
        with open(test_file, "wb") as fh:
            for idx in range(size_clamped):
                fh.write(block)
                if progress_cb and (idx % 4 == 0 or idx + 1 == size_clamped):
                    el = max(time.monotonic() - w_start, 0.001)
                    spd = (idx + 1) / el
                    progress_cb(5.0 + ((idx + 1) / size_clamped) * 45.0, f"Seq Write: {spd:.1f} MiB/s", spd)
            fh.flush()
            os.fsync(fh.fileno())
        write_mb_s = size_clamped / max(time.monotonic() - w_start, 0.001)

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
                    progress_cb(55.0 + (read_bytes / (size_clamped * 1024 * 1024)) * 44.0, f"Seq Read: {spd:.1f} MiB/s", spd)
        read_mb_s = (read_bytes / (1024 * 1024)) / max(time.monotonic() - r_start, 0.001)
    finally:
        if os.path.exists(test_file):
            try:
                os.remove(test_file)
            except OSError:
                pass

    elapsed = time.monotonic() - t0
    if progress_cb:
        progress_cb(100.0, f"Seq W={write_mb_s:.1f} MiB/s | R={read_mb_s:.1f} MiB/s", 0.0)
    return BenchmarkResult(mountpoint=mountpoint, test_mb=size_clamped, write_mb_s=round(write_mb_s, 2), read_mb_s=round(read_mb_s, 2), elapsed_sec=round(elapsed, 2))


def run_full_benchmark_suite(
    mountpoint: str,
    size_mb: int = 32,
    label: str = "USB Drive",
    progress_cb: ProgressCallback | None = None,
) -> FullBenchmarkResult:
    """Run CrystalDiskMark/KDiskMark-style Seq, 4K Random IOPS, Latency & Sustained curve suite."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Punto de montaje no válido: {mountpoint}")

    size_clamped = max(4, min(1024, int(size_mb)))
    test_file = os.path.join(mountpoint, f".androfus_fullbench_{os.getpid()}.tmp")
    one_mb = os.urandom(1024 * 1024)
    sustained: list[float] = []
    latencies_ms: list[float] = []

    try:
        # 1. Sequential Write + sustained samples
        w0 = time.monotonic()
        with open(test_file, "wb") as fh:
            for idx in range(size_clamped):
                b0 = time.perf_counter()
                fh.write(one_mb)
                dt = max(time.perf_counter() - b0, 1e-5)
                sustained.append(round(min(2500.0, 1.0 / dt), 2))
                if progress_cb and (idx % 2 == 0 or idx + 1 == size_clamped):
                    spd = (idx + 1) / max(time.monotonic() - w0, 0.001)
                    progress_cb(((idx + 1) / size_clamped) * 35.0, f"Seq Write: {spd:.1f} MiB/s", spd)
            fh.flush()
            os.fsync(fh.fileno())
        seq_write = size_clamped / max(time.monotonic() - w0, 0.001)

        # 2. Sequential Read
        r0 = time.monotonic()
        read_bytes = 0
        with open(test_file, "rb") as fh:
            while True:
                buf = fh.read(1024 * 1024)
                if not buf:
                    break
                read_bytes += len(buf)
        seq_read = (read_bytes / (1024 * 1024)) / max(time.monotonic() - r0, 0.001)
        if progress_cb:
            progress_cb(60.0, f"Seq Read: {seq_read:.1f} MiB/s — probando 4K aleatorios...", seq_read)

        # 3. Random 4K Write & Read + Latency
        ops = 128
        max_slot = max(1, (size_clamped * 1024 * 1024 // 4096) - 1)
        offsets = [random.randint(0, max_slot) * 4096 for _ in range(ops)]
        block_4k = os.urandom(4096)

        with open(test_file, "r+b") as fh:
            rw0 = time.perf_counter()
            for off in offsets:
                t_op = time.perf_counter()
                fh.seek(off)
                fh.write(block_4k)
                latencies_ms.append((time.perf_counter() - t_op) * 1000.0)
            fh.flush()
            os.fsync(fh.fileno())
            rw_dt = max(time.perf_counter() - rw0, 1e-4)

            rr0 = time.perf_counter()
            for off in offsets:
                t_op = time.perf_counter()
                fh.seek(off)
                _ = fh.read(4096)
                latencies_ms.append((time.perf_counter() - t_op) * 1000.0)
            rr_dt = max(time.perf_counter() - rr0, 1e-4)

        rnd4k_write_iops = int(ops / rw_dt)
        rnd4k_read_iops = int(ops / rr_dt)
        rnd4k_write_mb = (ops * 4096 / (1024 * 1024)) / rw_dt
        rnd4k_read_mb = (ops * 4096 / (1024 * 1024)) / rr_dt
    finally:
        if os.path.exists(test_file):
            try:
                os.remove(test_file)
            except OSError:
                pass

    latencies_ms.sort()
    avg_lat = sum(latencies_ms) / len(latencies_ms) if latencies_ms else 0.0
    p95_lat = latencies_ms[int(0.95 * (len(latencies_ms) - 1))] if latencies_ms else 0.0

    res = FullBenchmarkResult(
        label=label,
        mountpoint=mountpoint,
        test_mb=size_clamped,
        seq_read_mb_s=round(seq_read, 2),
        seq_write_mb_s=round(seq_write, 2),
        rnd4k_read_mb_s=round(rnd4k_read_mb, 2),
        rnd4k_write_mb_s=round(rnd4k_write_mb, 2),
        rnd4k_read_iops=rnd4k_read_iops,
        rnd4k_write_iops=rnd4k_write_iops,
        avg_latency_ms=round(avg_lat, 3),
        p95_latency_ms=round(p95_lat, 3),
        sustained_samples=tuple(sustained[:64]),
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    )
    save_benchmark_record(res)
    if progress_cb:
        progress_cb(100.0, f"Suite completada: Seq R={res.seq_read_mb_s} W={res.seq_write_mb_s} MiB/s", 0.0)
    return res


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
            with open(fpath, "wb") as fh:
                fh.write(_pattern_block(idx, block_bytes))
                fh.flush()
                os.fsync(fh.fileno())
            if progress_cb:
                progress_cb(((idx + 1) / num_blocks) * 50.0, f"Escribiendo bloque {idx + 1}/{num_blocks}", 0.0)

        for idx in range(num_blocks):
            fpath = os.path.join(test_dir, f"blk_{idx:04d}.bin")
            with open(fpath, "rb") as fh:
                actual = fh.read()
            if actual == _pattern_block(idx, block_bytes):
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
