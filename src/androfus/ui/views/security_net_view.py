"""Security & Network views: AndroVault AES-256, Autorun Vaccine/Malware, BadUSB Guard & Wi-Fi USB Server."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.security_lab import (  # noqa: E402
    BadUsbMonitor,
    apply_autorun_vaccine,
    check_autorun_vaccine,
    list_usb_hid_devices,
    quarantine_files,
    scan_usb_malware,
)
from androfus.core.vault_lab import decrypt_from_vault, encrypt_to_vault  # noqa: E402
from androfus.core.wifi_server import WifiUsbServer  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class VaultView(Gtk.ScrolledWindow):
    """AndroVault AES-256-GCM encrypted `.avlt` archive builder & restorer."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._source: str | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(
            title="AndroVault — Caja fuerte AES-256-GCM",
            description="Cifra archivos o carpetas enteras en formato .avlt con PBKDF2-SHA256 (600.000 iteraciones).",
        )
        self.src_row = Adw.ActionRow(title="Archivo, carpeta o .avlt origen", subtitle="Nada seleccionado")
        b_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_box.set_valign(Gtk.Align.CENTER)
        b_file = Gtk.Button(label="Archivo…")
        b_file.connect("clicked", lambda *_: self._pick(is_folder=False))
        b_dir = Gtk.Button(label="Carpeta…")
        b_dir.connect("clicked", lambda *_: self._pick(is_folder=True))
        b_box.append(b_file)
        b_box.append(b_dir)
        self.src_row.add_suffix(b_box)
        grp.add(self.src_row)

        self.pwd_row = Adw.PasswordEntryRow(title="Contraseña maestra del Vault")
        grp.add(self.pwd_row)

        act_row = Adw.ActionRow(title="Operación")
        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        act_box.set_valign(Gtk.Align.CENTER)
        enc_btn = Gtk.Button(label="Cifrar a .avlt…")
        enc_btn.add_css_class("suggested-action")
        enc_btn.connect("clicked", self._on_encrypt)
        dec_btn = Gtk.Button(label="Descifrar .avlt…")
        dec_btn.connect("clicked", self._on_decrypt)
        act_box.append(enc_btn)
        act_box.append(dec_btn)
        act_row.add_suffix(act_box)
        grp.add(act_row)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Estado de AndroVault")
        root.append(self.console)

    def _pick(self, is_folder: bool) -> None:
        dlg = Gtk.FileDialog(title="Elegir carpeta" if is_folder else "Elegir archivo")
        if is_folder:
            dlg.select_folder(self._get_window(), None, lambda d, r: self._finish_pick(d, r, True))
        else:
            dlg.open(self._get_window(), None, lambda d, r: self._finish_pick(d, r, False))

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, is_folder: bool) -> None:
        try:
            gf = dlg.select_folder_finish(res) if is_folder else dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._source = gf.get_path()
            self.src_row.set_subtitle(self._source)

    def _on_encrypt(self, *_args) -> None:
        if not self._source:
            self.console.append_line("[AVISO] Elige primero un archivo o carpeta.")
            return
        pwd = self.pwd_row.get_text()
        if not pwd:
            self.console.append_line("[AVISO] Escribe una contraseña.")
            return
        dlg = Gtk.FileDialog(title="Guardar Vault (.avlt)", initial_name=os.path.basename(self._source) + ".avlt")
        dlg.save(self._get_window(), None, lambda d, r: self._do_encrypt(d, r, pwd))

    def _do_encrypt(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, pwd: str) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        src = self._source
        dst = gf.get_path()
        assert src is not None
        self.console.clear()

        def _worker() -> None:
            try:
                out = encrypt_to_vault(src, dst, pwd)
                self.console.set_progress(100.0, "Vault cifrado correctamente.", 0.0)
                self.console.append_line(f"[OK] {out}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_decrypt(self, *_args) -> None:
        if not self._source:
            self.console.append_line("[AVISO] Elige primero el archivo .avlt.")
            return
        pwd = self.pwd_row.get_text()
        if not pwd:
            self.console.append_line("[AVISO] Introduce la contraseña del Vault.")
            return
        dlg = Gtk.FileDialog(title="Seleccionar carpeta donde restaurar")
        dlg.select_folder(self._get_window(), None, lambda d, r: self._do_decrypt(d, r, pwd))

    def _do_decrypt(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, pwd: str) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        src = self._source
        out_dir = gf.get_path()
        assert src is not None
        self.console.clear()

        def _worker() -> None:
            try:
                out = decrypt_from_vault(src, out_dir, pwd)
                self.console.set_progress(100.0, "Vault descifrado.", 0.0)
                self.console.append_line(f"[OK] Restaurado en: {out['output']}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()


class MalwareVaccineView(Gtk.ScrolledWindow):
    """Autorun Vaccine + USB Malware Triage Scanner & Quarantine."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._mount: str | None = None
        self._findings: list[str] = []

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Vacuna Autorun & Escáner USB")
        self.dir_row = Adw.ActionRow(title="USB montado", subtitle="Ninguna carpeta seleccionada")
        pick_btn = Gtk.Button(label="Elegir USB montado…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick)
        self.dir_row.add_suffix(pick_btn)
        grp.add(self.dir_row)

        self.vac_row = Adw.ActionRow(title="Estado de Vacuna Autorun", subtitle="Desconocido")
        vac_btn = Gtk.Button(label="Vacunar USB")
        vac_btn.set_valign(Gtk.Align.CENTER)
        vac_btn.add_css_class("suggested-action")
        vac_btn.connect("clicked", self._on_vaccinate)
        self.vac_row.add_suffix(vac_btn)
        grp.add(self.vac_row)

        scan_row = Adw.ActionRow(title="Escáner heurístico de amenazas USB")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b_scan = Gtk.Button(label="Escanear")
        b_scan.connect("clicked", self._on_scan)
        b_quar = Gtk.Button(label="Enviar a cuarentena")
        b_quar.add_css_class("destructive-action")
        b_quar.connect("clicked", self._on_quarantine)
        box.append(b_scan)
        box.append(b_quar)
        scan_row.add_suffix(box)
        grp.add(scan_row)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Informe de Seguridad USB")
        root.append(self.console)

    def _on_pick(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar punto de montaje USB")
        dlg.select_folder(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._mount = gf.get_path()
            self.dir_row.set_subtitle(self._mount)
            self.vac_row.set_subtitle(check_autorun_vaccine(self._mount))

    def _on_vaccinate(self, *_args) -> None:
        if not self._mount:
            self.console.append_line("[AVISO] Selecciona un USB montado.")
            return
        res = apply_autorun_vaccine(self._mount)
        self.vac_row.set_subtitle(res["status"])
        self.console.append_line(f"[OK] Vacuna activa en {res['path']}")

    def _on_scan(self, *_args) -> None:
        if not self._mount:
            self.console.append_line("[AVISO] Selecciona un USB montado.")
            return
        findings = scan_usb_malware(self._mount)
        self._findings = [f.path for f in findings]
        self.console.clear()
        if not findings:
            self.console.append_line("[LIMPIO] No se detectaron archivos sospechosos.")
        else:
            for f in findings:
                self.console.append_line(f"[{f.severity}] {f.reason}: {f.path} ({format_bytes(f.size_bytes)})")
        self.console.set_progress(100.0, f"{len(findings)} alertas encontradas", 0.0)

    def _on_quarantine(self, *_args) -> None:
        if not self._mount or not self._findings:
            self.console.append_line("[AVISO] Escanea primero para detectar archivos sospechosos.")
            return
        moved, errs = quarantine_files(self._mount, self._findings)
        self._findings = []
        self.console.append_line(f"[OK] Aislados {moved} archivo(s) en .androfus_quarantine (permisos 0400). Errores: {len(errs)}")


class BadUsbGuardView(Gtk.ScrolledWindow):
    """BadUSB HID Keyboard / Composite Interface Guard."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._monitor: BadUsbMonitor | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(
            title="BadUSB Guard — Monitor de dispositivos HID",
            description="Audita interfaces USB Clase 03 (Teclados/Ratones) y vigila nuevas inserciones en tiempo real.",
        )
        act = Adw.ActionRow(title="Control de vigilancia")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b_scan = Gtk.Button(label="Listar HID actuales")
        b_scan.connect("clicked", self._on_list_hid)
        self.watch_btn = Gtk.Button(label="Iniciar vigilancia udev")
        self.watch_btn.add_css_class("suggested-action")
        self.watch_btn.connect("clicked", self._on_toggle_watch)
        box.append(b_scan)
        box.append(self.watch_btn)
        act.add_suffix(box)
        grp.add(act)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Eventos HID / BadUSB")
        root.append(self.console)
        self._on_list_hid()

    def _on_list_hid(self, *_args) -> None:
        devs = list_usb_hid_devices()
        self.console.clear()
        self.console.append_line(f"Dispositivos USB HID conectados: {len(devs)}")
        for d in devs:
            self.console.append_line(f"  • [{d.vid_pid}] {d.manufacturer} {d.product} — {d.interface_info} ({d.sys_name})")

    def _on_toggle_watch(self, *_args) -> None:
        if self._monitor and self._monitor.is_running:
            self._monitor.stop()
            self._monitor = None
            self.watch_btn.set_label("Iniciar vigilancia udev")
            self.console.append_line("[BadUSB Guard] Monitor detenido.")
            return
        mon = BadUsbMonitor(on_event=self.console.append_line)
        mon.start()
        self._monitor = mon
        self.watch_btn.set_label("Detener vigilancia")
        self.console.append_line("[BadUSB Guard] Vigilando eventos USB en tiempo real...")

    def cleanup(self) -> None:
        if self._monitor:
            self._monitor.stop()
            self._monitor = None


class WifiServerView(Gtk.ScrolledWindow):
    """Wi-Fi USB HTTP Server view."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._folder: str = os.path.expanduser("~")
        self._server: WifiUsbServer | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title="Servidor Wi-Fi USB (HTTP LAN)")
        self.dir_row = Adw.ActionRow(title="Carpeta o USB compartido", subtitle=self._folder)
        pick_btn = Gtk.Button(label="Elegir carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.connect("clicked", self._on_pick)
        self.dir_row.add_suffix(pick_btn)
        grp.add(self.dir_row)

        self.port_row = Adw.EntryRow(title="Puerto HTTP")
        self.port_row.set_text("8080")
        grp.add(self.port_row)

        self.pin_row = Adw.EntryRow(title="PIN opcional (HTTP Basic Auth — vacío = libre)")
        grp.add(self.pin_row)

        self.url_row = Adw.ActionRow(title="URL activa", subtitle="Servidor detenido")
        self.toggle_btn = Gtk.Button(label="Iniciar servidor")
        self.toggle_btn.set_valign(Gtk.Align.CENTER)
        self.toggle_btn.add_css_class("suggested-action")
        self.toggle_btn.connect("clicked", self._on_toggle)
        self.url_row.add_suffix(self.toggle_btn)
        grp.add(self.url_row)
        root.append(grp)

        self.console = ConsoleProgressBox(title="Registro de peticiones HTTP")
        root.append(self.console)

    def _on_pick(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Elegir carpeta a compartir por Wi-Fi")
        dlg.select_folder(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._folder = gf.get_path()
            self.dir_row.set_subtitle(self._folder)

    def _on_toggle(self, *_args) -> None:
        if self._server and self._server.is_running:
            self._server.stop()
            self._server = None
            self.toggle_btn.set_label("Iniciar servidor")
            self.url_row.set_subtitle("Servidor detenido")
            self.console.append_line("[HTTP] Servidor detenido.")
            return
        try:
            port = int(self.port_row.get_text().strip() or "8080")
        except ValueError:
            self.console.append_line("[ERROR] Puerto inválido.")
            return
        srv = WifiUsbServer(
            self._folder,
            port=port,
            pin=self.pin_row.get_text().strip(),
            log_cb=self.console.append_line,
        )
        try:
            url = srv.start()
        except Exception as exc:  # noqa: BLE001
            self.console.append_line(f"[ERROR] {exc}")
            return
        self._server = srv
        self.toggle_btn.set_label("Detener servidor")
        self.url_row.set_subtitle(url)
        self.console.clear()
        self.console.append_line(f"[HTTP] Compartiendo {self._folder} en {url}")

    def cleanup(self) -> None:
        if self._server:
            self._server.stop()
            self._server = None
