"""Module 1 Extra: Official Linux/Rescue OS ISO Downloader view (VM/NFC removed)."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.os_downloader import OS_CATALOG, download_iso  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class OsDownloaderView(Gtk.ScrolledWindow):
    """Official Linux & Rescue ISO catalog + HTTPS streaming downloader."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._cancel = threading.Event()
        self._busy = False

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        dest_group = Adw.PreferencesGroup(title="Carpeta de descargas")
        default_dl = os.path.join(os.path.expanduser("~"), "Descargas")
        if not os.path.isdir(default_dl):
            default_dl = os.path.expanduser("~")
        self._dest_dir = default_dl
        self.dest_row = Adw.ActionRow(title="Directorio destino", subtitle=self._dest_dir)
        pick_btn = Gtk.Button(label="Cambiar carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick_folder)
        self.dest_row.add_suffix(pick_btn)
        dest_group.add(self.dest_row)
        root.append(dest_group)

        cat_group = Adw.PreferencesGroup(
            title="Distribuciones Linux y discos de rescate oficiales",
            description="Descarga directa HTTPS desde espejos oficiales.",
        )
        for entry in OS_CATALOG:
            row = Adw.ActionRow(
                title=f"{entry.name}  ({entry.approx_size})",
                subtitle=f"[{entry.category}] {entry.notes}",
            )
            dl_btn = Gtk.Button(label="Descargar")
            dl_btn.set_valign(Gtk.Align.CENTER)
            dl_btn.add_css_class("suggested-action")
            dl_btn.connect("clicked", lambda _b, e=entry: self._start_download(e.url, os.path.basename(e.url)))
            row.add_suffix(dl_btn)
            cat_group.add(row)
        root.append(cat_group)

        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancelar descarga")
        cancel_btn.add_css_class("destructive-action")
        cancel_btn.connect("clicked", lambda *_: self._cancel.set())
        ctrl_box.append(cancel_btn)
        root.append(ctrl_box)

        self.console = ConsoleProgressBox(title="Progreso de descarga")
        root.append(self.console)

    def _on_pick_folder(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar carpeta de descarga")
        dlg.select_folder(self._get_window(), None, self._on_folder_chosen)

    def _on_folder_chosen(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gfile = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gfile and gfile.get_path():
            self._dest_dir = gfile.get_path()
            self.dest_row.set_subtitle(self._dest_dir)

    def _start_download(self, url: str, filename: str) -> None:
        if self._busy:
            self.console.append_line("[AVISO] Ya hay una descarga en curso.")
            return
        self._busy = True
        self._cancel.clear()
        dst = os.path.join(self._dest_dir, filename)
        self.console.clear()
        self.console.append_line(f"Descargando {url}\n -> {dst}")

        def _worker() -> None:
            try:
                res = download_iso(url, dst, progress_cb=self.console.set_progress, cancel_event=self._cancel)
                self.console.append_line(f"[OK] Guardado ({format_bytes(int(res['bytes']))}): {dst}")
            except Exception as exc:  # noqa: BLE001
                self.console.set_progress(0.0, f"Error/Cancelado: {exc}", 0.0)
                self.console.append_line(f"[ERROR] {exc}")
            finally:
                GLib.idle_add(self._set_idle)

        threading.Thread(target=_worker, daemon=True).start()

    def _set_idle(self) -> bool:
        self._busy = False
        return False
