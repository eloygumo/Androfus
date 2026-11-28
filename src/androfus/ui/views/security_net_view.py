"""Module 11: AndroVault Ultra, LUKS2, USB Whitelist/Blacklist, USBGuard, ClamAV, GPG, BadUSB & Wi-Fi RO."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.image_tools import list_active_mounts  # noqa: E402
from androfus.core.luks_lab import is_luks_available  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.security_lab import (  # noqa: E402
    BadUsbMonitor,
    apply_autorun_vaccine,
    authorize_vid_pid,
    block_vid_pid,
    check_autorun_vaccine,
    evaluate_connected_usb_policy,
    list_usb_hid_devices,
    list_usbguard_devices,
    quarantine_files,
    scan_usb_malware,
    scan_with_clamav,
    usbguard_set_policy,
    verify_image_gpg_signature,
)
from androfus.core.vault_lab import decrypt_from_vault, encrypt_to_vault  # noqa: E402
from androfus.core.wifi_server import WifiUsbServer  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class SecurityNetView(Gtk.ScrolledWindow):
    """Unified USB Security Workspace: AndroVault Ultra, LUKS2, Policy, ClamAV, GPG, Vaccine, BadUSB & Wi-Fi RO."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._vault_source: str | None = None
        self._mountpoint: str | None = None
        self._findings: list[str] = []
        self._gpg_img: str | None = None
        self._gpg_sig: str | None = None
        self._wifi_dir: str | None = None
        self._wifi_server: WifiUsbServer | None = None
        self._badusb_monitor: BadUsbMonitor | None = None

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # ---- 1. AndroVault Ultra (Exclusivo Androfus) ----
        vgrp = Adw.PreferencesGroup(
            title="1. AndroVault Ultra — Cifrado exclusivo de Androfus",
            description="Formato binario propio (.avlt v2): cascada ChaCha20-Poly1305 + AES-256-GCM con Scrypt + PBKDF2-SHA512. Ilegible fuera de Androfus (ni Windows ni Android pueden abrirlo).",
        )
        self.vault_src_row = Adw.ActionRow(title="Archivo, carpeta o .avlt", subtitle="Nada seleccionado")
        vb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        vb.set_valign(Gtk.Align.CENTER)
        b_vf = Gtk.Button(label="Archivo…")
        b_vf.connect("clicked", lambda *_: self._pick_path(False, self._set_vault_src))
        b_vd = Gtk.Button(label="Carpeta…")
        b_vd.connect("clicked", lambda *_: self._pick_path(True, self._set_vault_src))
        vb.append(b_vf)
        vb.append(b_vd)
        self.vault_src_row.add_suffix(vb)
        vgrp.add(self.vault_src_row)

        self.vault_pwd = Adw.PasswordEntryRow(title="Contraseña maestra exclusiva")
        vgrp.add(self.vault_pwd)

        v_act = Adw.ActionRow(title="Acción Vault Ultra")
        va_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        va_box.set_valign(Gtk.Align.CENTER)
        enc_btn = Gtk.Button(label="Cifrar a .avlt Ultra…")
        enc_btn.add_css_class("suggested-action")
        enc_btn.connect("clicked", self._on_vault_encrypt)
        dec_btn = Gtk.Button(label="Descifrar .avlt…")
        dec_btn.connect("clicked", self._on_vault_decrypt)
        va_box.append(enc_btn)
        va_box.append(dec_btn)
        v_act.add_suffix(va_box)
        vgrp.add(v_act)
        root.append(vgrp)

        # ---- 2. LUKS2 Volúmenes Cifrados USB ----
        lgrp = Adw.PreferencesGroup(
            title="2. Volúmenes Cifrados LUKS2 (cryptsetup)",
            description=f"Estado de cryptsetup: {'Disponible' if is_luks_available() else 'No instalado (sudo apt install cryptsetup)'}",
        )
        self.luks_usb = UsbSelectorGroup(title="Unidad USB para volumen LUKS2")
        root.append(self.luks_usb)

        self.luks_part_row = Adw.SpinRow.new_with_range(1, 16, 1)
        self.luks_part_row.set_title("Número de partición (ej: 1)")
        self.luks_part_row.set_value(1)
        lgrp.add(self.luks_part_row)

        self.luks_fs_row = Adw.ComboRow(title="FS interior al desbloquear", model=Gtk.StringList.new(["ext4", "exfat", "fat32"]))
        lgrp.add(self.luks_fs_row)

        self.luks_mapper_row = Adw.EntryRow(title="Nombre de mapper (/dev/mapper/…)")
        self.luks_mapper_row.set_text("androfus_luks")
        lgrp.add(self.luks_mapper_row)

        self.luks_pwd_row = Adw.PasswordEntryRow(title="Contraseña LUKS2")
        lgrp.add(self.luks_pwd_row)

        self.luks_dry_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        lgrp.add(self.luks_dry_row)

        l_act = Adw.ActionRow(title="Gestión del contenedor LUKS2")
        l_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        l_box.set_valign(Gtk.Align.CENTER)
        lf_btn = Gtk.Button(label="Cifrar (luksFormat)")
        lf_btn.add_css_class("destructive-action")
        lf_btn.connect("clicked", self._on_luks_format)
        lo_btn = Gtk.Button(label="Abrir")
        lo_btn.connect("clicked", self._on_luks_open)
        lc_btn = Gtk.Button(label="Cerrar")
        lc_btn.connect("clicked", self._on_luks_close)
        for b in (lf_btn, lo_btn, lc_btn):
            l_box.append(b)
        l_act.add_suffix(l_box)
        lgrp.add(l_act)
        root.append(lgrp)

        # ---- 3. Política USB (Whitelist / Blacklist) & USBGuard ----
        pgrp = Adw.PreferencesGroup(
            title="3. Política de Dispositivos USB, Desconocidos y USBGuard",
            description="Autoriza o bloquea VID:PID confiables y consulta el estado de USBGuard del sistema.",
        )
        self.vid_pid_row = Adw.EntryRow(title="VID:PID objetivo (ej: 0781:5581)")
        pgrp.add(self.vid_pid_row)

        p_act = Adw.ActionRow(title="Reglas y evaluación")
        p_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        p_box.set_valign(Gtk.Align.CENTER)
        b_eval = Gtk.Button(label="Evaluar USBs conectados")
        b_eval.connect("clicked", self._on_eval_policy)
        b_allow = Gtk.Button(label="Autorizar")
        b_allow.add_css_class("suggested-action")
        b_allow.connect("clicked", lambda *_: self._on_set_vid_policy(True))
        b_block = Gtk.Button(label="Bloquear")
        b_block.add_css_class("destructive-action")
        b_block.connect("clicked", lambda *_: self._on_set_vid_policy(False))
        b_ug = Gtk.Button(label="USBGuard list")
        b_ug.connect("clicked", self._on_usbguard_list)
        for b in (b_eval, b_allow, b_block, b_ug):
            p_box.append(b)
        p_act.add_suffix(p_box)
        pgrp.add(p_act)

        self.ug_id_row = Adw.EntryRow(title="ID dispositivo USBGuard (para allow/block)")
        ug_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ug_box.set_valign(Gtk.Align.CENTER)
        ug_a = Gtk.Button(label="Permitir ID")
        ug_a.connect("clicked", lambda *_: self._on_ug_action("allow"))
        ug_b = Gtk.Button(label="Bloquear ID")
        ug_b.connect("clicked", lambda *_: self._on_ug_action("block"))
        ug_box.append(ug_a)
        ug_box.append(ug_b)
        self.ug_id_row.add_suffix(ug_box)
        pgrp.add(self.ug_id_row)
        root.append(pgrp)

        # ---- 4. Vacuna Autorun, Antivirus ClamAV, Firmas GPG & BadUSB Guard ----
        mgrp = Adw.PreferencesGroup(
            title="4. Vacuna Autorun, Malware/ClamAV, Firmas GPG y BadUSB HID Guard",
            description="Análisis heurístico, escaneo ClamAV, verificación GPG y detección en tiempo real de ataques HID BadUSB.",
        )
        self.mp_row = Adw.ActionRow(title="Pendrive montado (para Vacuna/Malware/ClamAV)", subtitle="Ninguno seleccionado")
        mp_btn = Gtk.Button(label="Carpeta USB…")
        mp_btn.set_valign(Gtk.Align.CENTER)
        mp_btn.connect("clicked", lambda *_: self._pick_path(True, self._set_mp))
        self.mp_row.add_suffix(mp_btn)
        mgrp.add(self.mp_row)

        m_act = Adw.ActionRow(title="Protección de contenido")
        m_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        m_box.set_valign(Gtk.Align.CENTER)
        b_vac = Gtk.Button(label="Vacunar autorun.inf")
        b_vac.connect("clicked", self._on_vaccinate)
        b_mal = Gtk.Button(label="Heurístico")
        b_mal.connect("clicked", self._on_scan_malware)
        b_quar = Gtk.Button(label="Cuarentena")
        b_quar.add_css_class("destructive-action")
        b_quar.connect("clicked", self._on_quarantine)
        b_clam = Gtk.Button(label="ClamAV")
        b_clam.connect("clicked", self._on_clamav)
        for b in (b_vac, b_mal, b_quar, b_clam):
            m_box.append(b)
        m_act.add_suffix(m_box)
        mgrp.add(m_act)

        gpg_row = Adw.ActionRow(title="Verificar firma GPG de ISO/IMG", subtitle="Selecciona imagen + archivo .sig/.asc")
        g_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        g_box.set_valign(Gtk.Align.CENTER)
        g_i = Gtk.Button(label="Imagen…")
        g_i.connect("clicked", lambda *_: self._pick_path(False, lambda p: setattr(self, "_gpg_img", p)))
        g_s = Gtk.Button(label="Firma .sig…")
        g_s.connect("clicked", lambda *_: self._pick_path(False, lambda p: setattr(self, "_gpg_sig", p)))
        g_v = Gtk.Button(label="Verificar GPG")
        g_v.add_css_class("suggested-action")
        g_v.connect("clicked", self._on_verify_gpg)
        for b in (g_i, g_s, g_v):
            g_box.append(b)
        gpg_row.add_suffix(g_box)
        mgrp.add(gpg_row)

        bad_row = Adw.ActionRow(title="Escudo BadUSB (teclados HID inyectados)")
        bad_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bad_box.set_valign(Gtk.Align.CENTER)
        b_hid = Gtk.Button(label="Listar HID")
        b_hid.connect("clicked", self._on_list_hid)
        self.badusb_btn = Gtk.Button(label="Activar guardia")
        self.badusb_btn.add_css_class("suggested-action")
        self.badusb_btn.connect("clicked", self._on_toggle_badusb)
        bad_box.append(b_hid)
        bad_box.append(self.badusb_btn)
        bad_row.add_suffix(bad_box)
        mgrp.add(bad_row)
        root.append(mgrp)

        # ---- 5. Montaje Solo-Lectura & Wi-Fi USB ----
        wgrp = Adw.PreferencesGroup(title="5. Montaje Solo-Lectura (Ghost Mounter) y Servidor Wi-Fi USB")
        self.ro_src_row = Adw.EntryRow(title="Origen a montar RO (ISO/IMG o partición /dev/sdX1)")
        wgrp.add(self.ro_src_row)
        self.ro_mp_row = Adw.EntryRow(title="Punto de montaje")
        self.ro_mp_row.set_text("/mnt/androfus_ro")
        wgrp.add(self.ro_mp_row)
        self.ro_loop_row = Adw.SwitchRow(title="Archivo imagen (-o loop,ro)", active=True)
        wgrp.add(self.ro_loop_row)

        ro_act = Adw.ActionRow(title="Montaje forense protegido contra escritura")
        ro_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ro_box.set_valign(Gtk.Align.CENTER)
        ro_m = Gtk.Button(label="Montar RO")
        ro_m.add_css_class("suggested-action")
        ro_m.connect("clicked", self._on_mount_ro)
        ro_u = Gtk.Button(label="Desmontar")
        ro_u.connect("clicked", self._on_unmount_ro)
        ro_l = Gtk.Button(label="Ver montajes")
        ro_l.connect("clicked", self._on_list_mounts)
        for b in (ro_m, ro_u, ro_l):
            ro_box.append(b)
        ro_act.add_suffix(ro_box)
        wgrp.add(ro_act)

        self.wifi_row = Adw.ActionRow(title="Carpeta/USB para compartir por HTTP LAN", subtitle="Sin carpeta")
        w_pick = Gtk.Button(label="Carpeta…")
        w_pick.set_valign(Gtk.Align.CENTER)
        w_pick.connect("clicked", lambda *_: self._pick_path(True, self._set_wifi_dir))
        self.wifi_row.add_suffix(w_pick)
        wgrp.add(self.wifi_row)

        self.wifi_port = Adw.SpinRow.new_with_range(1024, 65535, 1)
        self.wifi_port.set_title("Puerto HTTP")
        self.wifi_port.set_value(8080)
        wgrp.add(self.wifi_port)

        self.wifi_pin = Adw.EntryRow(title="PIN opcional de acceso")
        wgrp.add(self.wifi_pin)

        wifi_act = Adw.ActionRow(title="Servidor Wi-Fi USB", subtitle="Detenido")
        self.wifi_status_row = wifi_act
        self.wifi_btn = Gtk.Button(label="Iniciar servidor LAN")
        self.wifi_btn.set_valign(Gtk.Align.CENTER)
        self.wifi_btn.connect("clicked", self._on_toggle_wifi)
        wifi_act.add_suffix(self.wifi_btn)
        wgrp.add(wifi_act)
        root.append(wgrp)

        self.console = ConsoleProgressBox(title="Registro de Seguridad USB, Vault Ultra y Red")
        root.append(self.console)

    # ---- Path helpers ----
    def _pick_path(self, is_folder: bool, setter) -> None:
        dlg = Gtk.FileDialog(title="Elegir carpeta" if is_folder else "Elegir archivo")
        if is_folder:
            dlg.select_folder(self._get_window(), None, lambda d, r: self._finish_pick(d, r, True, setter))
        else:
            dlg.open(self._get_window(), None, lambda d, r: self._finish_pick(d, r, False, setter))

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, is_folder: bool, setter) -> None:
        try:
            gf = dlg.select_folder_finish(res) if is_folder else dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            setter(gf.get_path())

    def _set_vault_src(self, path: str) -> None:
        self._vault_source = path
        self.vault_src_row.set_subtitle(path)

    def _set_mp(self, path: str) -> None:
        self._mountpoint = path
        st = check_autorun_vaccine(path)
        self.mp_row.set_subtitle(f"{path} (Vacuna: {st})")

    def _set_wifi_dir(self, path: str) -> None:
        self._wifi_dir = path
        self.wifi_row.set_subtitle(path)

    # ---- Vault Ultra ----
    def _on_vault_encrypt(self, *_args) -> None:
        if not self._vault_source:
            self.console.append_line("[AVISO] Selecciona un archivo o carpeta origen.")
            return
        pwd = self.vault_pwd.get_text()
        if not pwd:
            self.console.append_line("[AVISO] Introduce una contraseña maestra.")
            return
        dlg = Gtk.FileDialog(title="Guardar contenedor exclusivo .avlt", initial_name=os.path.basename(self._vault_source.rstrip("/")) + ".avlt")
        dlg.save(self._get_window(), None, lambda d, r: self._finish_vault_enc(d, r, self._vault_source, pwd))

    def _finish_vault_enc(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, src: str, pwd: str) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        out_path = gf.get_path()
        self.console.clear()
        self.console.set_progress(15.0, "Cifrando con AndroVault Ultra (Scrypt + ChaCha20 + AES-GCM)...")

        def _worker() -> None:
            try:
                info = encrypt_to_vault(src, out_path, pwd)
                self.console.set_progress(100.0, "Vault Ultra creado")
                self.console.append_line(
                    f"[OK] {info['cipher']} | Origen: {info['original_name']} ({format_bytes(int(info['vault_size']))}) | Salida: {out_path}"
                )
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR Vault] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_vault_decrypt(self, *_args) -> None:
        if not self._vault_source or not self._vault_source.lower().endswith(".avlt"):
            self.console.append_line("[AVISO] Selecciona un archivo .avlt cifrado.")
            return
        pwd = self.vault_pwd.get_text()
        if not pwd:
            self.console.append_line("[AVISO] Introduce la contraseña maestra.")
            return
        dlg = Gtk.FileDialog(title="Carpeta destino para restaurar")
        dlg.select_folder(self._get_window(), None, lambda d, r: self._finish_vault_dec(d, r, self._vault_source, pwd))

    def _finish_vault_dec(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, avlt_path: str, pwd: str) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        out_dir = gf.get_path()
        self.console.clear()
        self.console.set_progress(20.0, "Verificando firma y descifrando Vault Ultra...")

        def _worker() -> None:
            try:
                info = decrypt_from_vault(avlt_path, out_dir, pwd)
                self.console.set_progress(100.0, f"Descifrado: {info['original_name']}")
                self.console.append_line(f"[OK] Restaurado en {info['output']}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR Vault] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    # ---- LUKS2 ----
    def _on_luks_format(self, *_args) -> None:
        dev = self.luks_usb.get_selected_device()
        dry = self.luks_dry_row.get_active()
        pwd = self.luks_pwd_row.get_text()
        if not pwd:
            self.console.append_line("[AVISO] Escribe una contraseña LUKS2.")
            return
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return
        target = dev.path if dev else "/dev/sdz"
        pnum = str(int(self.luks_part_row.get_value()))
        fs = ["ext4", "exfat", "fat32"][self.luks_fs_row.get_selected()]

        def _go() -> None:
            args = ["luks-format", "--device", target, "--number", pnum, "--fs", fs, "--passphrase", pwd]
            if dry:
                args.append("--dry-run")
            self._run_helper("Cifrar partición LUKS2", args)

        if dry:
            _go()
        else:
            confirm_destructive_action(self._get_window(), f"¿Cifrar con LUKS2 la partición {pnum}?", f"Se destruirán todos los datos actuales de la partición {pnum} en {target}.", "Sí, cifrar", _go)

    def _on_luks_open(self, *_args) -> None:
        dev = self.luks_usb.get_selected_device()
        dry = self.luks_dry_row.get_active()
        pwd = self.luks_pwd_row.get_text()
        if not pwd or (not dev and not dry):
            self.console.append_line("[AVISO] Se requiere USB y contraseña LUKS2.")
            return
        args = ["luks-open", "--device", dev.path if dev else "/dev/sdz", "--number", str(int(self.luks_part_row.get_value())), "--mapper", self.luks_mapper_row.get_text().strip() or "androfus_luks", "--passphrase", pwd]
        if dry:
            args.append("--dry-run")
        self._run_helper("Abrir volumen LUKS2", args)

    def _on_luks_close(self, *_args) -> None:
        args = ["luks-close", "--mapper", self.luks_mapper_row.get_text().strip() or "androfus_luks"]
        if self.luks_dry_row.get_active():
            args.append("--dry-run")
        self._run_helper("Cerrar volumen LUKS2", args)

    # ---- Policy & USBGuard ----
    def _on_eval_policy(self, *_args) -> None:
        self.console.clear()
        for item in evaluate_connected_usb_policy():
            self.console.append_line(f"[{item['status']}] {item['vid_pid']}  {item['product']} ({item['sys_name']})")

    def _on_set_vid_policy(self, allow: bool) -> None:
        vp = self.vid_pid_row.get_text().strip()
        if ":" not in vp:
            self.console.append_line("[AVISO] Introduce VID:PID válido (ej: 0781:5581).")
            return
        if allow:
            authorize_vid_pid(vp)
            self.console.append_line(f"[OK] {vp} añadido a Lista Autorizada.")
        else:
            block_vid_pid(vp)
            self.console.append_line(f"[BLOQUEADO] {vp} añadido a Lista Bloqueada.")

    def _on_usbguard_list(self, *_args) -> None:
        self.console.clear()
        ok, out = list_usbguard_devices()
        self.console.append_line(out if ok else f"[INFO] {out}")

    def _on_ug_action(self, action: str) -> None:
        dev_id = self.ug_id_row.get_text().strip()
        if not dev_id:
            return
        ok, out = usbguard_set_policy(dev_id, action)
        self.console.append_line(f"[{'OK' if ok else 'ERROR'}] {out or action}")

    # ---- Vaccine / Malware / ClamAV / GPG / BadUSB ----
    def _on_vaccinate(self, *_args) -> None:
        if not self._mountpoint:
            self.console.append_line("[AVISO] Selecciona la carpeta del pendrive.")
            return
        res = apply_autorun_vaccine(self._mountpoint)
        self.mp_row.set_subtitle(f"{self._mountpoint} (Vacuna: {res['status']})")
        self.console.append_line(f"[OK] Vacuna autorun.inf activa en {res['path']}")

    def _on_scan_malware(self, *_args) -> None:
        if not self._mountpoint:
            return
        self.console.clear()
        findings = scan_usb_malware(self._mountpoint)
        self._findings = [f.path for f in findings]
        if not findings:
            self.console.append_line("[OK] 0 amenazas heurísticas encontradas.")
        else:
            for f in findings:
                self.console.append_line(f"[{f.severity}] {f.reason}: {f.path} ({format_bytes(f.size_bytes)})")

    def _on_quarantine(self, *_args) -> None:
        if not self._mountpoint or not self._findings:
            self.console.append_line("[INFO] Ejecuta primero el escáner heurístico.")
            return
        cnt, moved = quarantine_files(self._mountpoint, self._findings)
        self._findings = []
        self.console.append_line(f"[OK] {cnt} archivo(s) movidos a .androfus_quarantine: {moved}")

    def _on_clamav(self, *_args) -> None:
        target = self._mountpoint
        if not target:
            self.console.append_line("[AVISO] Selecciona una carpeta USB para escanear.")
            return
        self.console.clear()
        self.console.set_progress(25.0, "Ejecutando ClamAV…")

        def _worker() -> None:
            ok, out = scan_with_clamav(target)
            self.console.set_progress(100.0, "ClamAV finalizado" if ok else "ClamAV aviso/hallazgo")
            for ln in out.splitlines():
                self.console.append_line(ln)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_verify_gpg(self, *_args) -> None:
        if not self._gpg_img or not self._gpg_sig:
            self.console.append_line("[AVISO] Selecciona imagen y archivo de firma .sig/.asc.")
            return
        self.console.clear()
        ok, out = verify_image_gpg_signature(self._gpg_img, self._gpg_sig)
        self.console.append_line(f"[{'FIRMA VÁLIDA' if ok else 'GPG ERROR'}]\n{out}")

    def _on_list_hid(self, *_args) -> None:
        self.console.clear()
        devs = list_usb_hid_devices()
        if not devs:
            self.console.append_line("No se detectaron interfaces HID.")
        for d in devs:
            self.console.append_line(f"• {d.sys_name} [{d.vid_pid}] {d.manufacturer} {d.product} — {d.interface_info}")

    def _on_toggle_badusb(self, *_args) -> None:
        if self._badusb_monitor and self._badusb_monitor.is_running:
            self._badusb_monitor.stop()
            self._badusb_monitor = None
            self.badusb_btn.set_label("Activar guardia")
            self.console.append_line("[BadUSB] Guardia detenida.")
            return
        self._badusb_monitor = BadUsbMonitor(lambda msg: self.console.append_line(msg))
        self._badusb_monitor.start()
        self.badusb_btn.set_label("Detener guardia")

    # ---- Ghost RO Mount & Wi-Fi USB ----
    def _on_mount_ro(self, *_args) -> None:
        src = self.ro_src_row.get_text().strip()
        mp = self.ro_mp_row.get_text().strip() or "/mnt/androfus_ro"
        if not src:
            self.console.append_line("[AVISO] Indica archivo ISO/IMG o partición /dev/sdX1.")
            return
        args = ["mount-ro", "--source", src, "--mountpoint", mp]
        if self.ro_loop_row.get_active():
            args.append("--loop")
        self._run_helper("Montar Solo-Lectura", args)

    def _on_unmount_ro(self, *_args) -> None:
        mp = self.ro_mp_row.get_text().strip() or "/mnt/androfus_ro"
        self._run_helper("Desmontar", ["unmount-path", "--mountpoint", mp])

    def _on_list_mounts(self, *_args) -> None:
        self.console.clear()
        mounts = list_active_mounts(filter_prefix="/mnt")
        for m in mounts or []:
            self.console.append_line(f"{m.source} -> {m.target} ({m.fstype}, {m.options})")
        if not mounts:
            self.console.append_line("Sin montajes activos en /mnt.")

    def _on_toggle_wifi(self, *_args) -> None:
        if self._wifi_server and self._wifi_server.is_running:
            self._wifi_server.stop()
            self._wifi_server = None
            self.wifi_btn.set_label("Iniciar servidor LAN")
            self.wifi_status_row.set_subtitle("Detenido")
            self.console.append_line("[Wi-Fi USB] Servidor detenido.")
            return
        if not self._wifi_dir:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        srv = WifiUsbServer(
            self._wifi_dir,
            port=int(self.wifi_port.get_value()),
            pin=self.wifi_pin.get_text().strip(),
            log_cb=lambda ln: self.console.append_line(f"[HTTP] {ln}"),
        )
        srv.start()
        self._wifi_server = srv
        self.wifi_btn.set_label("Detener servidor LAN")
        self.wifi_status_row.set_subtitle(f"Activo en {srv.url}")
        self.console.append_line(f"[Wi-Fi USB] Sirviendo en {srv.url}")

    def _run_helper(self, title: str, args: list[str]) -> None:
        self.console.clear()
        self.console.set_progress(15.0, f"{title}…")

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 50.0)), str(ev.get("message", title)))

            code, result, err = run_privileged_helper(args, on_event=_ev)
            if code == 0:
                self.console.set_progress(100.0, f"{title} completado")
                if result:
                    self.console.append_line(f"[OK] {result}")
            else:
                self.console.append_line(f"[ERROR] {err or result}")

        threading.Thread(target=_worker, daemon=True).start()

    def cleanup(self) -> None:
        if self._badusb_monitor and self._badusb_monitor.is_running:
            self._badusb_monitor.stop()
        if self._wifi_server and self._wifi_server.is_running:
            self._wifi_server.stop()
