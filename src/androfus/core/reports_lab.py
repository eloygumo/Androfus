"""One-click Management Reports & JSON / CSV / TXT / PDF 1.4 Exporter."""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from typing import Any

from androfus import HOMEPAGE, __version__
from androfus.core.benchmark_lab import load_benchmark_history
from androfus.core.config import get_app_name
from androfus.core.disks import format_bytes, list_usb_disks
from androfus.core.kernel_lab import list_usb_descriptors, run_system_self_test
from androfus.core.security_lab import evaluate_connected_usb_policy


def collect_full_system_report() -> dict[str, Any]:
    """Gather a complete hardware, USB, security policy, benchmark, and self-test report."""
    usbs = []
    try:
        for d in list_usb_disks():
            usbs.append({
                "path": d.path,
                "size": format_bytes(d.size_bytes),
                "transport": d.transport,
                "model": f"{d.vendor} {d.model}".strip(),
                "serial": d.serial,
                "mounts": ", ".join(d.active_mountpoints),
            })
    except Exception:  # noqa: BLE001
        pass

    descriptors = [
        {
            "vid_pid": x.vid_pid,
            "product": f"{x.manufacturer} {x.product}".strip(),
            "usb_version": x.usb_version,
            "speed_mbps": x.speed_mbps,
            "max_power": x.max_power,
            "driver": x.driver,
        }
        for x in list_usb_descriptors()
    ]
    checks = [
        {"name": c.name, "category": c.category, "status": c.status, "detail": c.detail}
        for c in run_system_self_test()
    ]
    return {
        "app_name": get_app_name(),
        "version": __version__,
        "homepage": HOMEPAGE,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "removable_usb_disks": usbs,
        "usb_descriptors": descriptors,
        "usb_security_policy": evaluate_connected_usb_policy(),
        "benchmarks": load_benchmark_history()[:10],
        "self_test": checks,
    }


def _report_to_text_lines(report: dict[str, Any]) -> list[str]:
    lines = [
        f"{report.get('app_name', 'Androfus')} v{report.get('version', '')} — SYSTEM & USB REPORT",
        f"Generated: {report.get('generated_at', '')}",
        f"Homepage : {report.get('homepage', '')}",
        "",
        "== REMOVABLE USB DISKS ==",
    ]
    for d in report.get("removable_usb_disks") or [{"path": "None", "size": "-", "model": "No removable USBs"}]:
        lines.append(f"  * {d.get('path')}  {d.get('size')}  {d.get('model')}  ({d.get('mounts', '')})")

    lines.append("")
    lines.append("== USB BUS DESCRIPTORS ==")
    for x in report.get("usb_descriptors") or []:
        lines.append(f"  * [{x['vid_pid']}] {x['product']} | USB {x['usb_version']} | {x['speed_mbps']} Mbps | {x['max_power']} | drv={x['driver']}")

    lines.append("")
    lines.append("== USB SECURITY POLICY ==")
    for p in report.get("usb_security_policy") or []:
        lines.append(f"  * [{p['status']}] {p['vid_pid']} {p['product']}")

    lines.append("")
    lines.append("== SYSTEM SELF-TEST ==")
    for c in report.get("self_test") or []:
        lines.append(f"  * [{c['status']}] {c['category']} / {c['name']}: {c['detail']}")

    return lines


def _pdf_escape(text: str) -> str:
    latin = text.encode("latin-1", errors="replace").decode("latin-1")
    return latin.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_minimal_pdf(lines: list[str]) -> bytes:
    """Generate a valid multi-page PDF 1.4 document using only Python stdlib."""
    lines_per_page = 52
    pages_chunks = [lines[i : i + lines_per_page] for i in range(0, max(1, len(lines)), lines_per_page)]
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font (Helvetica)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    page_obj_ids: list[int] = []
    next_id = 4

    page_entries: list[tuple[int, int, bytes]] = []
    for chunk in pages_chunks:
        stream_lines = ["BT", "/F1 9 Tf", "40 800 Td", "13 TL"]
        for idx, ln in enumerate(chunk):
            safe = _pdf_escape(ln[:105])
            if idx == 0:
                stream_lines.append(f"({safe}) Tj")
            else:
                stream_lines.append(f"T* ({safe}) Tj")
        stream_lines.append("ET")
        stream_bytes = ("\n".join(stream_lines) + "\n").encode("latin-1")

        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)
        page_entries.append((page_id, content_id, stream_bytes))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for page_id, content_id, stream_bytes in page_entries:
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def export_report(report: dict[str, Any], out_path: str, fmt: str | None = None) -> str:
    """Export report in `json`, `csv`, `txt`, or `pdf` format."""
    chosen = (fmt or os.path.splitext(out_path)[1].lstrip(".") or "txt").lower().strip()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    if chosen == "json":
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
    elif chosen == "csv":
        with open(out_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Section", "Key", "Value", "Detail"])
            for d in report.get("removable_usb_disks") or []:
                writer.writerow(["USB_DISK", d["path"], d["size"], d["model"]])
            for x in report.get("usb_descriptors") or []:
                writer.writerow(["USB_DESC", x["vid_pid"], x["speed_mbps"], x["product"]])
            for p in report.get("usb_security_policy") or []:
                writer.writerow(["SECURITY", p["vid_pid"], p["status"], p["product"]])
            for c in report.get("self_test") or []:
                writer.writerow(["SELF_TEST", c["name"], c["status"], c["detail"]])
    elif chosen == "pdf":
        pdf_bytes = _build_minimal_pdf(_report_to_text_lines(report))
        with open(out_path, "wb") as fh:
            fh.write(pdf_bytes)
    else:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(_report_to_text_lines(report)) + "\n")
    return out_path
