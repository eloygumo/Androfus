"""Wi-Fi USB HTTP Server — Share any USB drive or folder over LAN with optional PIN auth."""

from __future__ import annotations

import base64
import html
import io
import os
import socket
import threading
import urllib.parse
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from androfus.core.disks import format_bytes


def get_local_lan_ip() -> str:
    """Best-effort detection of the primary LAN IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class _AndrofusHttpHandler(SimpleHTTPRequestHandler):
    """Styled Obsidian Emerald file browser with optional Basic Auth & log hook."""

    def __init__(
        self,
        *args,
        directory: str,
        pin: str = "",
        log_cb: Callable[[str], None] | None = None,
        **kwargs,
    ) -> None:
        self._pin = pin
        self._log_cb = log_cb
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        msg = f"{self.address_string()} - {format % args}"
        if self._log_cb:
            self._log_cb(msg)

    def _is_authorized(self) -> bool:
        if not self._pin:
            return True
        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(auth_header[6:]).decode("utf-8")
            _user, _, pwd = decoded.partition(":")
            return pwd == self._pin
        except Exception:
            return False

    def do_GET(self) -> None:  # noqa: N802
        if not self._is_authorized():
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Basic realm="Androfus Wi-Fi USB Server"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        super().do_GET()

    def list_directory(self, path: str) -> io.BytesIO | None:
        try:
            entries = sorted(os.listdir(path), key=lambda a: (not os.path.isdir(os.path.join(path, a)), a.lower()))
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND, "No se puede listar la carpeta")
            return None

        displaypath = html.escape(urllib.parse.unquote(self.path))
        rows: list[str] = []
        if self.path not in ("", "/"):
            rows.append('<tr><td>📁 <a href="../">.. (Subir)</a></td><td>—</td></tr>')
        for name in entries:
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            href = urllib.parse.quote(name) + ("/" if is_dir else "")
            icon = "📁" if is_dir else "📄"
            size_txt = "Carpeta" if is_dir else format_bytes(os.path.getsize(full))
            rows.append(
                f"<tr><td>{icon} <a href=\"{href}\">{html.escape(name)}</a></td>"
                f"<td style=\"text-align:right;color:#9ca3af\">{size_txt}</td></tr>"
            )

        page = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Androfus Wi-Fi USB — {displaypath}</title>
<style>
body {{ background:#000; color:#e5e7eb; font-family:system-ui,sans-serif; max-width:860px; margin:28px auto; padding:0 16px; }}
h1 {{ color:#34d399; font-size:20px; }}
.card {{ background:#1c1c1e; border:1px solid #2c2c2e; border-radius:14px; padding:16px; }}
table {{ width:100%; border-collapse:collapse; }}
td {{ padding:8px 6px; border-bottom:1px solid #2c2c2e; }}
a {{ color:#34d399; text-decoration:none; font-weight:600; }}
a:hover {{ text-decoration:underline; }}
</style></head>
<body>
<h1>Androfus Wi-Fi USB Server — {displaypath}</h1>
<div class="card"><table>{''.join(rows) or '<tr><td>Carpeta vacía</td></tr>'}</table></div>
</body></html>"""
        encoded = page.encode("utf-8")
        buf = io.BytesIO(encoded)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        return buf


class WifiUsbServer:
    """Background HTTP server sharing a local folder or mounted USB drive."""

    def __init__(
        self,
        root_dir: str,
        host: str = "0.0.0.0",
        port: int = 8080,
        pin: str = "",
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        if not os.path.isdir(root_dir):
            raise FileNotFoundError(f"Carpeta no encontrada: {root_dir}")
        self.root_dir = root_dir
        self.host = host
        self.requested_port = port
        self.pin = pin
        self.log_cb = log_cb
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    @property
    def bound_port(self) -> int:
        if self._httpd is None:
            return self.requested_port
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        ip = "127.0.0.1" if self.host == "127.0.0.1" else get_local_lan_ip()
        return f"http://{ip}:{self.bound_port}/"

    def start(self) -> str:
        if self._httpd is not None:
            return self.url
        handler_cls = partial(
            _AndrofusHttpHandler,
            directory=self.root_dir,
            pin=self.pin,
            log_cb=self.log_cb,
        )
        self._httpd = ThreadingHTTPServer((self.host, self.requested_port), handler_cls)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
