"""Linux NFC Lab — USB reader detection, NDEF URI/Text encoder & decoder, tag history."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone

from androfus.core.disks import system_env
from androfus.core.kernel_lab import list_usb_descriptors

KNOWN_NFC_READERS = {
    "072f:2200": "ACS ACR122U NFC Reader",
    "072f:2224": "ACS ACR1252U NFC Reader",
    "04e6:5591": "SCM SCL3711 NFC Reader",
    "1fc9:010c": "NXP PN532 / PN533 USB NFC",
    "9ac4:4b8f": "Proxmark3 / Chameleon NFC",
}

NDEF_URI_PREFIXES = (
    "",
    "http://www.",
    "https://www.",
    "http://",
    "https://",
    "tel:",
    "mailto:",
)


@dataclass(frozen=True)
class NdefDecodedRecord:
    tnf: int
    record_type: str
    payload_text: str
    raw_hex: str


def detect_nfc_environment() -> dict[str, object]:
    """Detect attached USB NFC readers and installed Linux NFC tools."""
    env = system_env()
    descriptors = list_usb_descriptors()
    readers = [
        f"{KNOWN_NFC_READERS[d.vid_pid]} ({d.vid_pid})"
        for d in descriptors
        if d.vid_pid.lower() in KNOWN_NFC_READERS
    ]
    pcsc_scan = shutil.which("pcsc_scan", path=env["PATH"])
    nfc_list = shutil.which("nfc-list", path=env["PATH"])
    return {
        "readers": readers,
        "pcsc_scan": pcsc_scan,
        "nfc_list": nfc_list,
    }


def scan_nfc_tag() -> tuple[bool, str]:
    """Attempt to read an NFC tag using `nfc-list` or `pcsc_scan`."""
    env_info = detect_nfc_environment()
    env = system_env()
    if env_info["nfc_list"]:
        proc = subprocess.run([str(env_info["nfc_list"])], capture_output=True, text=True, env=env, timeout=10)
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        _append_nfc_history("nfc-list scan", out.strip()[:200])
        return proc.returncode == 0, out.strip()
    if env_info["pcsc_scan"]:
        proc = subprocess.run([str(env_info["pcsc_scan"]), "-r"], capture_output=True, text=True, env=env, timeout=5)
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        _append_nfc_history("pcsc_scan", out.strip()[:200])
        return proc.returncode == 0, out.strip()
    return False, (
        "No hay lector NFC o herramientas instaladas (nfc-list / pcsc_scan).\n"
        "Para lectores USB como ACR122U en Debian/Ubuntu: sudo apt install pcsc-tools libnfc-bin\n"
        "Igualmente puedes usar el codificador/decodificador NDEF integrado aquí abajo."
    )


def encode_ndef_uri(uri: str) -> bytes:
    """Encode an HTTP/HTTPS/mailto/tel URI into a binary NDEF URI record (MB=1,ME=1,SR=1,TNF=1)."""
    prefix_code = 0
    rest = uri
    for idx, prefix in enumerate(NDEF_URI_PREFIXES):
        if idx > 0 and uri.startswith(prefix):
            prefix_code = idx
            rest = uri[len(prefix) :]
            break
    payload = bytes([prefix_code]) + rest.encode("utf-8")
    if len(payload) > 255:
        raise ValueError("URI demasiado larga para NDEF Short Record (>255 bytes).")
    # Header: MB=1(0x80) | ME=1(0x40) | SR=1(0x10) | TNF=0x01 => 0xD1
    return bytes([0xD1, 0x01, len(payload), ord("U")]) + payload


def encode_ndef_text(text: str, lang: str = "en") -> bytes:
    """Encode a UTF-8 Text string into a binary NDEF Text record (TNF=1, Type='T')."""
    lang_bytes = lang.encode("ascii", errors="ignore")[:63]
    status = len(lang_bytes) & 0x3F
    payload = bytes([status]) + lang_bytes + text.encode("utf-8")
    if len(payload) > 255:
        raise ValueError("Texto demasiado largo para NDEF Short Record (>255 bytes).")
    return bytes([0xD1, 0x01, len(payload), ord("T")]) + payload


def decode_ndef_message(raw: bytes) -> list[NdefDecodedRecord]:
    """Decode one or more NDEF Short/Normal records from raw bytes."""
    records: list[NdefDecodedRecord] = []
    pos = 0
    while pos < len(raw):
        flags = raw[pos]
        tnf = flags & 0x07
        sr = bool(flags & 0x10)
        il = bool(flags & 0x08)
        pos += 1
        if pos >= len(raw):
            break
        type_len = raw[pos]
        pos += 1
        if sr:
            payload_len = raw[pos]
            pos += 1
        else:
            payload_len = int.from_bytes(raw[pos : pos + 4], "big")
            pos += 4
        id_len = 0
        if il:
            id_len = raw[pos]
            pos += 1
        rec_type = raw[pos : pos + type_len].decode("ascii", errors="replace")
        pos += type_len + id_len
        payload = raw[pos : pos + payload_len]
        pos += payload_len

        decoded_txt = payload.decode("utf-8", errors="replace")
        if tnf == 1 and rec_type == "U" and payload:
            code = payload[0]
            prefix = NDEF_URI_PREFIXES[code] if code < len(NDEF_URI_PREFIXES) else ""
            decoded_txt = prefix + payload[1:].decode("utf-8", errors="replace")
        elif tnf == 1 and rec_type == "T" and payload:
            lang_len = payload[0] & 0x3F
            lang_code = payload[1 : 1 + lang_len].decode("ascii", errors="replace")
            body = payload[1 + lang_len :].decode("utf-8", errors="replace")
            decoded_txt = f"[{lang_code}] {body}"

        records.append(
            NdefDecodedRecord(
                tnf=tnf,
                record_type=rec_type or f"TNF={tnf}",
                payload_text=decoded_txt,
                raw_hex=payload.hex().upper(),
            )
        )
        if flags & 0x40:  # ME flag
            break
    return records


def _nfc_history_path() -> str:
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(cfg, "androfus", "nfc_history.json")


def _append_nfc_history(action: str, detail: str) -> None:
    path = _nfc_history_path()
    items = load_nfc_history()
    items.insert(0, {
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "action": action,
        "detail": detail,
    })
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(items[:50], fh, indent=2, ensure_ascii=False)
    except OSError:
        pass


def load_nfc_history() -> list[dict[str, str]]:
    try:
        with open(_nfc_history_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []
