"""Hardware Lab view: Serial UART Console & ADB / Fastboot Toolkit."""

from __future__ import annotations

import shlex
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.adb_lab import (  # noqa: E402
    AndroidDevice,
    extract_apk,
    list_android_devices,
    list_installed_packages,
    run_adb_command,
    run_fastboot_command,
)
from androfus.core.serial_lab import (  # noqa: E402
    BAUD_RATES,
    SerialPortInfo,
    SerialSession,
    list_serial_ports,
)


class HardwareLabView(Gtk.ScrolledWindow):
    """Tab hosting the Serial UART interactive console and ADB/Fastboot controls."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._serial_ports: list[SerialPortInfo] = []
        self._serial_session: SerialSession | None = None
        self._android_devices: list[AndroidDevice] = []

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(root)
        self.set_child(clamp)

        # ---- 1. SERIAL UART CONSOLE ----
        uart_group = Adw.PreferencesGroup(
            title="Consola Serial UART (CH340 / CP2102 / FTDI / Arduino / ESP32)",
            description="Si ves 'Permission denied' en /dev/ttyUSB0, añade tu usuario al grupo dialout: sudo usermod -aG dialout $USER",
        )
        self._port_model = Gtk.StringList.new([])
        self.port_row = Adw.ComboRow(title="Puerto serial", model=self._port_model)
        refresh_uart_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_uart_btn.set_valign(Gtk.Align.CENTER)
        refresh_uart_btn.add_css_class("flat")
        refresh_uart_btn.connect("clicked", lambda *_: self._refresh_serial_ports())
        self.port_row.add_suffix(refresh_uart_btn)
        uart_group.add(self.port_row)

        self.baud_row = Adw.ComboRow(
            title="Velocidad (Baudios)",
            model=Gtk.StringList.new([str(b) for b in BAUD_RATES]),
        )
        self.baud_row.set_selected(BAUD_RATES.index(115200))
        uart_group.add(self.baud_row)

        self.hex_row = Adw.SwitchRow(title="Mostrar datos recibidos en HEX", active=False)
        uart_group.add(self.hex_row)

        conn_row = Adw.ActionRow(title="Conexión serial")
        self.uart_connect_btn = Gtk.Button(label="Conectar")
        self.uart_connect_btn.set_valign(Gtk.Align.CENTER)
        self.uart_connect_btn.add_css_class("suggested-action")
        self.uart_connect_btn.connect("clicked", self._on_toggle_serial)
        conn_row.add_suffix(self.uart_connect_btn)
        uart_group.add(conn_row)
        root.append(uart_group)

        uart_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        uart_card.add_css_class("androfus-card")
        uart_scroll = Gtk.ScrolledWindow(min_content_height=140)
        self.uart_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        self.uart_view.add_css_class("androfus-console")
        self.uart_buf = self.uart_view.get_buffer()
        uart_scroll.set_child(self.uart_view)
        uart_card.append(uart_scroll)

        uart_send_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.uart_entry = Gtk.Entry(placeholder_text="Comando UART (se envía con CRLF)…", hexpand=True)
        self.uart_entry.connect("activate", self._on_send_uart)
        send_btn = Gtk.Button(label="Enviar")
        send_btn.add_css_class("suggested-action")
        send_btn.connect("clicked", self._on_send_uart)
        clear_uart_btn = Gtk.Button(label="Limpiar")
        clear_uart_btn.connect("clicked", lambda *_: self.uart_buf.set_text(""))
        uart_send_box.append(self.uart_entry)
        uart_send_box.append(send_btn)
        uart_send_box.append(clear_uart_btn)
        uart_card.append(uart_send_box)
        root.append(uart_card)

        # ---- 2. ADB & FASTBOOT TOOLKIT ----
        adb_group = Adw.PreferencesGroup(title="Panel ADB & Fastboot")
        self._adb_model = Gtk.StringList.new([])
        self.adb_row = Adw.ComboRow(title="Dispositivo Android detectado", model=self._adb_model)
        refresh_adb_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_adb_btn.set_valign(Gtk.Align.CENTER)
        refresh_adb_btn.add_css_class("flat")
        refresh_adb_btn.connect("clicked", lambda *_: self._refresh_android_devices())
        self.adb_row.add_suffix(refresh_adb_btn)
        adb_group.add(self.adb_row)

        quick_row = Adw.ActionRow(title="Acciones rápidas")
        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_bar.set_valign(Gtk.Align.CENTER)
        for lbl, cb in [
            ("Info", self._on_adb_info),
            ("Instalar APK…", self._on_adb_install_apk),
            ("Recovery", lambda *_: self._run_adb(["reboot", "recovery"])),
            ("Bootloader", lambda *_: self._run_adb(["reboot", "bootloader"])),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", cb)
            btn_bar.append(b)
        quick_row.add_suffix(btn_bar)
        adb_group.add(quick_row)

        # APK Extractor sub-row
        self._pkg_model = Gtk.StringList.new(["Pulsa 'Listar Apps' para cargar paquetes instalados"])
        self.pkg_row = Adw.ComboRow(title="Extractor de APKs instalados", model=self._pkg_model)
        list_pkg_btn = Gtk.Button(label="Listar Apps")
        list_pkg_btn.set_valign(Gtk.Align.CENTER)
        list_pkg_btn.connect("clicked", self._on_load_packages)
        pull_pkg_btn = Gtk.Button(label="Extraer APK…")
        pull_pkg_btn.set_valign(Gtk.Align.CENTER)
        pull_pkg_btn.add_css_class("suggested-action")
        pull_pkg_btn.connect("clicked", self._on_extract_selected_apk)
        self.pkg_row.add_suffix(list_pkg_btn)
        self.pkg_row.add_suffix(pull_pkg_btn)
        adb_group.add(self.pkg_row)
        self._packages: list[str] = []

        root.append(adb_group)

        adb_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        adb_card.add_css_class("androfus-card")
        adb_scroll = Gtk.ScrolledWindow(min_content_height=150)
        self.adb_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        self.adb_view.add_css_class("androfus-console")
        self.adb_buf = self.adb_view.get_buffer()
        adb_scroll.set_child(self.adb_view)
        adb_card.append(adb_scroll)

        adb_cmd_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.adb_entry = Gtk.Entry(
            placeholder_text="Comando ADB o Fastboot (ej: shell getprop ro.product.model  o  fastboot getvar all)",
            hexpand=True,
        )
        self.adb_entry.connect("activate", self._on_run_custom_adb)
        run_btn = Gtk.Button(label="Ejecutar")
        run_btn.add_css_class("suggested-action")
        run_btn.connect("clicked", self._on_run_custom_adb)
        adb_cmd_box.append(self.adb_entry)
        adb_cmd_box.append(run_btn)
        adb_card.append(adb_cmd_box)
        root.append(adb_card)

        self._refresh_serial_ports()
        self._refresh_android_devices()

    # ---- UART helpers ----
    def _refresh_serial_ports(self) -> None:
        self._serial_ports = list_serial_ports()
        self._port_model.splice(0, self._port_model.get_n_items(), [])
        if not self._serial_ports:
            self._port_model.append("Sin puertos seriales detectados (/dev/ttyUSB*, /dev/ttyACM*)")
        else:
            for p in self._serial_ports:
                self._port_model.append(p.display_name)
        self.port_row.set_selected(0)

    def _append_uart(self, text: str) -> None:
        GLib.idle_add(self._append_buf, self.uart_buf, self.uart_view, text)

    def _append_adb(self, text: str) -> None:
        GLib.idle_add(self._append_buf, self.adb_buf, self.adb_view, text)

    @staticmethod
    def _append_buf(buf: Gtk.TextBuffer, view: Gtk.TextView, text: str) -> bool:
        buf.insert(buf.get_end_iter(), text)
        mark = buf.create_mark(None, buf.get_end_iter(), False)
        view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
        return False

    def _on_toggle_serial(self, *_args) -> None:
        if self._serial_session and self._serial_session.is_open:
            self._serial_session.close()
            self._serial_session = None
            self.uart_connect_btn.set_label("Conectar")
            self._append_uart("\n[UART] Desconectado.\n")
            return

        if not self._serial_ports:
            self._append_uart("[AVISO] No hay ningún puerto serial disponible.\n")
            return
        port = self._serial_ports[self.port_row.get_selected()].device
        baud = BAUD_RATES[self.baud_row.get_selected()]

        def _on_data(chunk: bytes) -> None:
            if self.hex_row.get_active():
                txt = " ".join(f"{b:02X}" for b in chunk) + " "
            else:
                txt = chunk.decode("utf-8", errors="replace")
            self._append_uart(txt)

        def _on_err(msg: str) -> None:
            self._append_uart(f"\n[ERROR UART] {msg}\n")

        session = SerialSession(port, baudrate=baud, on_data=_on_data, on_error=_on_err)
        try:
            session.open()
        except Exception as exc:  # noqa: BLE001
            self._append_uart(f"[ERROR] No se pudo abrir {port}: {exc}\n")
            return

        self._serial_session = session
        self.uart_connect_btn.set_label("Desconectar")
        self._append_uart(f"[UART] Conectado a {port} @ {baud} bps.\n")

    def _on_send_uart(self, *_args) -> None:
        if not self._serial_session or not self._serial_session.is_open:
            self._append_uart("[AVISO] Conecta un puerto UART primero.\n")
            return
        text = self.uart_entry.get_text()
        try:
            self._serial_session.write((text + "\r\n").encode("utf-8"))
            self._append_uart(f"> {text}\n")
            self.uart_entry.set_text("")
        except Exception as exc:  # noqa: BLE001
            self._append_uart(f"[ERROR] {exc}\n")

    # ---- ADB / Fastboot helpers ----
    def _refresh_android_devices(self) -> None:
        def _worker() -> None:
            try:
                devices, tools = list_android_devices()
            except Exception as exc:  # noqa: BLE001
                self._append_adb(f"[ERROR] {exc}\n")
                return
            GLib.idle_add(self._apply_android_devices, devices, tools)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_android_devices(self, devices: list[AndroidDevice], tools: dict) -> bool:
        self._android_devices = devices
        self._adb_model.splice(0, self._adb_model.get_n_items(), [])
        if not devices:
            adb_ok = bool(tools.get("adb"))
            fb_ok = bool(tools.get("fastboot"))
            msg = (
                "Sin dispositivos Android conectados"
                if (adb_ok or fb_ok)
                else "Instala adb/fastboot (sudo apt install adb fastboot)"
            )
            self._adb_model.append(msg)
        else:
            for d in devices:
                self._adb_model.append(d.display_name)
        self.adb_row.set_selected(0)
        return False

    def _selected_android_serial(self) -> tuple[str | None, str]:
        if not self._android_devices:
            return None, "adb"
        idx = self.adb_row.get_selected()
        if 0 <= idx < len(self._android_devices):
            dev = self._android_devices[idx]
            return dev.serial, dev.mode
        return None, "adb"

    def _run_adb(self, args: list[str], mode_override: str | None = None) -> None:
        serial, detected_mode = self._selected_android_serial()
        mode = mode_override or detected_mode
        self._append_adb(f"$ {mode} {' '.join(args)}\n")

        def _worker() -> None:
            if mode == "fastboot":
                code, out = run_fastboot_command(serial, args)
            else:
                code, out = run_adb_command(serial, args)
            self._append_adb((out or f"(código {code})") + "\n\n")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_adb_info(self, *_args) -> None:
        self._run_adb(
            [
                "shell",
                "echo Model: $(getprop ro.product.model); echo Android: $(getprop ro.build.version.release); echo ABI: $(getprop ro.product.cpu.abi)",
            ],
            mode_override="adb",
        )

    def _on_adb_install_apk(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="Seleccionar archivo APK para instalar vía ADB")
        ff = Gtk.FileFilter()
        ff.set_name("Paquetes Android (*.apk)")
        ff.add_pattern("*.apk")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(ff)
        dialog.set_filters(store)
        dialog.open(self._get_window(), None, self._handle_apk_pick)

    def _handle_apk_pick(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(res)
        except GLib.Error:
            return
        if gfile and gfile.get_path():
            self._run_adb(["install", "-r", gfile.get_path()], mode_override="adb")

    def _on_run_custom_adb(self, *_args) -> None:
        raw = self.adb_entry.get_text().strip()
        if not raw:
            return
        tokens = shlex.split(raw)
        mode_override = None
        if tokens[0] in {"adb", "fastboot"}:
            mode_override = tokens[0]
            tokens = tokens[1:]
        if not tokens:
            return
        self.adb_entry.set_text("")
        self._run_adb(tokens, mode_override=mode_override)

    def _on_load_packages(self, *_args) -> None:
        serial, _ = self._selected_android_serial()
        self._append_adb("$ adb shell pm list packages -3\n")

        def _worker() -> None:
            pkgs, err = list_installed_packages(serial, third_party_only=True)
            GLib.idle_add(self._apply_packages, pkgs, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_packages(self, pkgs: list[str], err: str) -> bool:
        self._packages = pkgs
        self._pkg_model.splice(0, self._pkg_model.get_n_items(), [])
        if not pkgs:
            self._pkg_model.append(err or "No se encontraron apps de usuario")
            self._append_adb(f"[APK Extractor] {err or 'Sin paquetes.'}\n")
        else:
            for p in pkgs:
                self._pkg_model.append(p)
            self._append_adb(f"[APK Extractor] {len(pkgs)} paquetes cargados.\n")
        self.pkg_row.set_selected(0)
        return False

    def _on_extract_selected_apk(self, *_args) -> None:
        if not self._packages:
            self._append_adb("[AVISO] Pulsa primero 'Listar Apps' con un teléfono ADB conectado.\n")
            return
        pkg = self._packages[self.pkg_row.get_selected()]
        dialog = Gtk.FileDialog(title=f"Elegir carpeta destino para {pkg}.apk")
        dialog.select_folder(self._get_window(), None, lambda d, r: self._handle_extract_dir(d, r, pkg))

    def _handle_extract_dir(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult, pkg: str) -> None:
        try:
            folder = dialog.select_folder_finish(res)
        except GLib.Error:
            return
        if not folder or not folder.get_path():
            return
        out_dir = folder.get_path()
        serial, _ = self._selected_android_serial()
        self._append_adb(f"Extrayendo {pkg} -> {out_dir}…\n")

        def _worker() -> None:
            ok, msg = extract_apk(serial, pkg, out_dir)
            self._append_adb(f"[{'OK' if ok else 'ERROR'}] {msg}\n")

        threading.Thread(target=_worker, daemon=True).start()

    def cleanup(self) -> None:
        if self._serial_session and self._serial_session.is_open:
            self._serial_session.close()
