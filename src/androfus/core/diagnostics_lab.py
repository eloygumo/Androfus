"""Storage Diagnostics Lab: SMART, Temperature, I/O Errors, Stability & Auto-Diagnosis."""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import time
from typing import Any

from androfus.core.disks import system_env, validate_target_device


def read_smart_data(device_path: str) -> dict[str, Any]:
    """Query SMART health & temperature using `smartctl -a -j` (with `-d sat` USB bridge fallback)."""
    smartctl = shutil.which("smartctl", path=system_env()["PATH"])
    if not smartctl:
        return {
            "available": False,
            "error": "smartctl no instalado (sudo apt install smartmontools)",
            "health": "UNKNOWN",
            "temperature_c": None,
        }

    raw_json: dict[str, Any] = {}
    for extra_args in ([], ["-d", "sat"]):
        proc = subprocess.run(
            [smartctl, "-a", "-j", *extra_args, device_path],
            capture_output=True,
            text=True,
            env=system_env(),
            timeout=10,
        )
        if proc.stdout.strip():
            try:
                parsed = json.loads(proc.stdout)
                if parsed.get("device") or parsed.get("smart_status") or parsed.get("temperature"):
                    raw_json = parsed
                    break
            except json.JSONDecodeError:
                pass

    if not raw_json:
        return {
            "available": False,
            "error": "Puente USB sin soporte SMART o se requiere elevación de permisos.",
            "health": "UNSUPPORTED",
            "temperature_c": None,
        }

    passed = raw_json.get("smart_status", {}).get("passed")
    temp = raw_json.get("temperature", {}).get("current")
    power_hours = raw_json.get("power_on_time", {}).get("hours")
    return {
        "available": True,
        "health": "PASSED" if passed is True else ("FAILED" if passed is False else "UNKNOWN"),
        "temperature_c": temp,
        "power_on_hours": power_hours,
        "model_name": raw_json.get("model_name", ""),
        "serial_number": raw_json.get("serial_number", ""),
    }


def read_io_errors_and_stats(device_name: str) -> dict[str, Any]:
    """Read kernel block statistics from `/sys/block/<device_name>/stat` and error counters."""
    stat_path = f"/sys/block/{device_name}/stat"
    result: dict[str, Any] = {"device": device_name, "available": False, "reads": 0, "writes": 0, "in_flight": 0, "io_errors": 0}
    if os.path.isfile(stat_path):
        try:
            with open(stat_path, "r", encoding="utf-8") as fh:
                cols = fh.read().split()
            if len(cols) >= 11:
                result.update({
                    "available": True,
                    "reads": int(cols[0]),
                    "read_sectors": int(cols[2]),
                    "writes": int(cols[4]),
                    "write_sectors": int(cols[6]),
                    "in_flight": int(cols[8]),
                    "io_ticks_ms": int(cols[9]),
                })
        except (OSError, ValueError):
            pass

    err_path = f"/sys/block/{device_name}/device/ioerr_cnt"
    if os.path.isfile(err_path):
        try:
            with open(err_path, "r", encoding="utf-8") as fh:
                raw_val = fh.read().strip()
            result["io_errors"] = int(raw_val, 16) if raw_val.startswith("0x") else int(raw_val)
        except (OSError, ValueError):
            pass
    return result


def run_stability_analysis(mountpoint: str, samples: int = 8) -> dict[str, Any]:
    """Measure repeated 1 MiB synced write/read latencies to detect USB drops or thermal throttling."""
    if not os.path.isdir(mountpoint):
        raise FileNotFoundError(f"Carpeta no válida: {mountpoint}")

    n = max(3, min(30, int(samples)))
    latencies_ms: list[float] = []
    payload = os.urandom(1024 * 1024)
    test_file = os.path.join(mountpoint, f".androfus_stab_{os.getpid()}.tmp")
    disconnects = 0

    try:
        for _ in range(n):
            if not os.path.isdir(mountpoint):
                disconnects += 1
                break
            t0 = time.perf_counter()
            try:
                with open(test_file, "wb") as fh:
                    fh.write(payload)
                    fh.flush()
                    os.fsync(fh.fileno())
                with open(test_file, "rb") as fh:
                    _ = fh.read()
            except OSError:
                disconnects += 1
                break
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    finally:
        if os.path.exists(test_file):
            try:
                os.remove(test_file)
            except OSError:
                pass

    if not latencies_ms:
        return {"stable": False, "disconnects": disconnects or 1, "min_ms": 0.0, "avg_ms": 0.0, "max_ms": 0.0, "jitter_ms": 0.0}

    avg_ms = statistics.mean(latencies_ms)
    stdev_ms = statistics.pstdev(latencies_ms) if len(latencies_ms) > 1 else 0.0
    return {
        "stable": disconnects == 0 and stdev_ms < avg_ms * 1.5,
        "disconnects": disconnects,
        "samples": len(latencies_ms),
        "min_ms": round(min(latencies_ms), 2),
        "avg_ms": round(avg_ms, 2),
        "max_ms": round(max(latencies_ms), 2),
        "jitter_ms": round(stdev_ms, 2),
    }


def run_auto_device_diagnosis(device_path: str) -> dict[str, Any]:
    """Run automated multi-point health diagnosis on a removable USB drive."""
    dev = validate_target_device(device_path)
    smart = read_smart_data(device_path)
    io_stats = read_io_errors_and_stats(dev.name)

    issues: list[str] = []
    if smart.get("health") == "FAILED":
        issues.append("SMART reporta fallo inminente de unidad")
    if int(io_stats.get("io_errors", 0)) > 0:
        issues.append(f"Errores de E/S en el kernel: {io_stats['io_errors']}")
    temp = smart.get("temperature_c")
    if isinstance(temp, (int, float)) and temp >= 65:
        issues.append(f"Temperatura elevada ({temp} °C)")
    if not dev.partitions:
        issues.append("Sin tabla de particiones o particiones detectadas")

    overall = "CRITICAL" if smart.get("health") == "FAILED" or int(io_stats.get("io_errors", 0)) > 5 else (
        "WARNING" if issues else "HEALTHY"
    )
    return {
        "device": dev.path,
        "display": dev.display_name,
        "overall": overall,
        "smart": smart,
        "io_stats": io_stats,
        "issues": issues,
    }
