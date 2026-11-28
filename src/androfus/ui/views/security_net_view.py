"""Module 11: AndroVault Ultra, LUKS2, USB Whitelist/Blacklist, USBGuard, ClamAV, GPG, BadUSB & Wi-Fi RO."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.i18n import tr as _  # noqa: E402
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

        # ---- 1. AndroVault Ultra (Exclusively Decryptable by Androfus) ----
        vgrp = Adw.PreferencesGroup(
            title=_("1. AndroVault Ultra — Exclusive Androfus Encryption"),
            description=_(
                "Proprietary binary container (.avlt v2): ChaCha20-Poly1305 + AES-256-GCM cascade with Scrypt + PBKDF2-SHA512. Unreadable outside Androfus (Windows/Android cannot open it)."
            ),
        )
        self.vault_src_row = Adw.ActionRow(title=_("Source file, folder, or .avlt"), subtitle=_("Nothing selected"))
        vb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        vb.set_valign(Gtk.Align.CENTER)
        b_vf = Gtk.Button(label=_("File…"))
        b_vf.connect("clicked", lambda *_: self._pick_path(False, self._set_vault_src))
        b_vd = Gtk.Button(label=_("Folder…"))
        b_vd.connect("clicked", lambda *_: self._pick_path(True, self._set_vault_src))
        vb.append(b_vf)
        vb.append(b_vd)
        self.vault_src_row.add_suffix(vb)
        vgrp.add(self.vault_src_row)

        self.vault_pwd = Adw.PasswordEntryRow(title=_("Master vault passphrase"))
        vgrp.add(self.vault_pwd)

        v_act = Adw.ActionRow(title=_("Vault Ultra action"))
        va_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        va_box.set_valign(Gtk.Align.CENTER)
        enc_btn = Gtk.Button(label=_("Encrypt to .avlt Ultra…"))
        enc_btn.add_css_class("suggested-action")
        enc_btn.connect("clicked", self._on_vault_encrypt)
        dec_btn = Gtk.Button(label=_("Decrypt .avlt…"))
        dec_btn.connect("clicked", self._on_vault_decrypt)
        va_box.append(enc_btn)
        va_box.append(dec_btn)
        v_act.add_suffix(va_box)
        vgrp.add(v_act)
        root.append(vgrp)

        # ---- 2. LUKS2 Encrypted USB Volumes ----
        luks_status_txt = _("Available") if is_luks_available() else _("Not installed (sudo apt install cryptsetup)")
        lgrp = Adw.PreferencesGroup(
            title=_("2. LUKS2 Encrypted USB Volumes (cryptsetup)"),
            description=_("cryptsetup status: {status}", status=luks_status_txt),
        )
        self.luks_usb = UsbSelectorGroup(title=_("USB Drive for LUKS2 Volume"))
        root.append(self.luks_usb)

        self.luks_part_row = Adw.SpinRow.new_with_range(1, 16, 1)
        self.luks_part_row.set_title(_("Partition number (e.g. 1)"))
        self.luks_part_row.set_value(1)
        lgrp.add(self.luks_part_row)

        self.luks_fs_row = Adw.ComboRow(title=_("Inner unlocked filesystem"), model=Gtk.StringList.new(["ext4", "exfat", "fat32"]))
        lgrp.add(self.luks_fs_row)

        self.luks_mapper_row = Adw.EntryRow(title=_("Mapper name (/dev/mapper/…)"))
        self.luks_mapper_row.set_text("androfus_luks")
        lgrp.add(self.luks_mapper_row)

        self.luks_pwd_row = Adw.PasswordEntryRow(title=_("LUKS2 passphrase"))
        lgrp.add(self.luks_pwd_row)

        self.luks_dry_row = Adw.SwitchRow(title=_("Simulation mode (--dry-run)"), active=False)
        lgrp.add(self.luks_dry_row)

        l_act = Adw.ActionRow(title=_("LUKS2 container actions"))
        l_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        l_box.set_valign(Gtk.Align.CENTER)
        lf_btn = Gtk.Button(label=_("Encrypt (luksFormat)"))
        lf_btn.add_css_class("destructive-action")
        lf_btn.connect("clicked", self._on_luks_format)
        lo_btn = Gtk.Button(label=_("Unlock"))
        lo_btn.connect("clicked", self._on_luks_open)
        lc_btn = Gtk.Button(label=_("Lock"))
        lc_btn.connect("clicked", self._on_luks_close)
        for b in (lf_btn, lo_btn, lc_btn):
            l_box.append(b)
        l_act.add_suffix(l_box)
        lgrp.add(l_act)
        root.append(lgrp)

        # ---- 3. USB Device Policy & USBGuard ----
        pgrp = Adw.PreferencesGroup(
            title=_("3. USB Device Whitelist/Blacklist, Unknown Devices & USBGuard"),
            description=_("Authorize or block trusted VID:PID identifiers and inspect system USBGuard rules."),
        )
        self.vid_pid_row = Adw.EntryRow(title=_("Target VID:PID (e.g. 0781:5581)"))
        pgrp.add(self.vid_pid_row)

        p_act = Adw.ActionRow(title=_("Policy rules & evaluation"))
        p_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        p_box.set_valign(Gtk.Align.CENTER)
        b_eval = Gtk.Button(label=_("Evaluate Connected USBs"))
        b_eval.connect("clicked", self._on_eval_policy)
        b_allow = Gtk.Button(label=_("Authorize"))
        b_allow.add_css_class("suggested-action")
        b_allow.connect("clicked", lambda *_: self._on_set_vid_policy(True))
        b_block = Gtk.Button(label=_("Block"))
        b_block.add_css_class("destructive-action")
        b_block.connect("clicked", lambda *_: self._on_set_vid_policy(False))
        b_ug = Gtk.Button(label=_("USBGuard List"))
        b_ug.connect("clicked", self._on_usbguard_list)
        for b in (b_eval, b_allow, b_block, b_ug):
            p_box.append(b)
        p_act.add_suffix(p_box)
        pgrp.add(p_act)

        self.ug_id_row = Adw.EntryRow(title=_("USBGuard device ID (for allow/block)"))
        ug_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ug_box.set_valign(Gtk.Align.CENTER)
        ug_a = Gtk.Button(label=_("Allow ID"))
        ug_a.connect("clicked", lambda *_: self._on_ug_action("allow"))
        ug_b = Gtk.Button(label=_("Block ID"))
        ug_b.connect("clicked", lambda *_: self._on_ug_action("block"))
        ug_box.append(ug_a)
        ug_box.append(ug_b)
        self.ug_id_row.add_suffix(ug_box)
        pgrp.add(self.ug_id_row)
        root.append(pgrp)

        # ---- 4. Autorun Vaccine, ClamAV, GPG & BadUSB Guard ----
        mgrp = Adw.PreferencesGroup(
            title=_("4. Autorun Vaccine, Malware/ClamAV, GPG Signatures & BadUSB HID Guard"),
            description=_("Heuristic malware triage, ClamAV scan, GPG signature verification, and real-time BadUSB detection."),
        )
        self.mp_row = Adw.ActionRow(title=_("Mounted USB folder (Vaccine/Malware/ClamAV)"), subtitle=_("None selected"))
        mp_btn = Gtk.Button(label=_("USB Folder…"))
        mp_btn.set_valign(Gtk.Align.CENTER)
        mp_btn.connect("clicked", lambda *_: self._pick_path(True, self._set_mp))
        self.mp_row.add_suffix(mp_btn)
        mgrp.add(self.mp_row)

        m_act = Adw.ActionRow(title=_("Content protection"))
        m_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        m_box.set_valign(Gtk.Align.CENTER)
        b_vac = Gtk.Button(label=_("Apply autorun.inf Vaccine"))
        b_vac.connect("clicked", self._on_vaccinate)
        b_mal = Gtk.Button(label=_("Heuristic Scan"))
        b_mal.connect("clicked", self._on_scan_malware)
        b_quar = Gtk.Button(label=_("Quarantine"))
        b_quar.add_css_class("destructive-action")
        b_quar.connect("clicked", self._on_quarantine)
        b_clam = Gtk.Button(label="ClamAV")
        b_clam.connect("clicked", self._on_clamav)
        for b in (b_vac, b_mal, b_quar, b_clam):
            m_box.append(b)
        m_act.add_suffix(m_box)
        mgrp.add(m_act)

        gpg_row = Adw.ActionRow(title=_("Verify ISO/IMG GPG signature"), subtitle=_("Select image + .sig/.asc file"))
        g_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        g_box.set_valign(Gtk.Align.CENTER)
        g_i = Gtk.Button(label=_("Image…"))
        g_i.connect("clicked", lambda *_: self._pick_path(False, lambda p: setattr(self, "_gpg_img", p)))
        g_s = Gtk.Button(label=_("Signature .sig…"))
        g_s.connect("clicked", lambda *_: self._pick_path(False, lambda p: setattr(self, "_gpg_sig", p)))
        g_v = Gtk.Button(label=_("Verify GPG"))
        g_v.add_css_class("suggested-action")
        g_v.connect("clicked", self._on_verify_gpg)
        for b in (g_i, g_s, g_v):
            g_box.append(b)
        gpg_row.add_suffix(g_box)
        mgrp.add(gpg_row)

        bad_row = Adw.ActionRow(title=_("BadUSB HID Guard (keystroke injection monitor)"))
        bad_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bad_box.set_valign(Gtk.Align.CENTER)
        b_hid = Gtk.Button(label=_("List HID"))
        b_hid.connect("clicked", self._on_list_hid)
        self.badusb_btn = Gtk.Button(label=_("Enable Guard"))
        self.badusb_btn.add_css_class("suggested-action")
        self.badusb_btn.connect("clicked", self._on_toggle_badusb)
        bad_box.append(b_hid)
        bad_box.append(self.badusb_btn)
        bad_row.add_suffix(bad_box)
        mgrp.add(bad_row)
        root.append(mgrp)

        # ---- 5. Read-Only Ghost Mount & Wi-Fi USB Server ----
        wgrp = Adw.PreferencesGroup(title=_("5. Read-Only Mount (Ghost Mounter) & Wi-Fi USB Server"))
        self.ro_src_row = Adw.EntryRow(title=_("Source to mount RO (ISO/IMG or /dev/sdX1 partition)"))
        wgrp.add(self.ro_src_row)
        self.ro_mp_row = Adw.EntryRow(title=_("Mountpoint"))
        self.ro_mp_row.set_text("/mnt/androfus_ro")
        wgrp.add(self.ro_mp_row)
        self.ro_loop_row = Adw.SwitchRow(title=_("Image file (-o loop,ro)"), active=True)
        wgrp.add(self.ro_loop_row)

        ro_act = Adw.ActionRow(title=_("Write-protected forensic mount"))
        ro_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ro_box.set_valign(Gtk.Align.CENTER)
        ro_m = Gtk.Button(label=_("Mount RO"))
        ro_m.add_css_class("suggested-action")
        ro_m.connect("clicked", self._on_mount_ro)
        ro_u = Gtk.Button(label=_("Unmount"))
        ro_u.connect("clicked", self._on_unmount_ro)
        ro_l = Gtk.Button(label=_("Active Mounts"))
        ro_l.connect("clicked", self._on_list_mounts)
        for b in (ro_m, ro_u, ro_l):
            ro_box.append(b)
        ro_act.add_suffix(ro_box)
        wgrp.add(ro_act)

        self.wifi_row = Adw.ActionRow(title=_("Folder/USB to share over LAN HTTP"), subtitle=_("No folder selected"))
        w_pick = Gtk.Button(label=_("Folder…"))
        w_pick.set_valign(Gtk.Align.CENTER)
        w_pick.connect("clicked", lambda *_: self._pick_path(True, self._set_wifi_dir))
        self.wifi_row.add_suffix(w_pick)
        wgrp.add(self.wifi_row)

        self.wifi_port = Adw.SpinRow.new_with_range(1024, 65535, 1)
        self.wifi_port.set_title(_("HTTP port"))
        self.wifi_port.set_value(8080)
        wgrp.add(self.wifi_port)

        self.wifi_pin = Adw.EntryRow(title=_("Optional access PIN"))
        wgrp.add(self.wifi_pin)

        wifi_act = Adw.ActionRow(title=_("Wi-Fi USB Server"), subtitle=_("Stopped"))
        self.wifi_status_row = wifi_act
        self.wifi_btn = Gtk.Button(label=_("Start LAN Server"))
        self.wifi_btn.set_valign(Gtk.Align.CENTER)
        self.wifi_btn.connect("clicked", self._on_toggle_wifi)
        wifi_act.add_suffix(self.wifi_btn)
        wgrp.add(wifi_act)
        root.append(wgrp)

        self.console = ConsoleProgressBox(title=_("USB Security, Vault Ultra & Network Log"))
        root.append(self.console)

    # ---- Path helpers ----
    def _pick_path(self, is_folder: bool, setter) -> None:
        dlg = Gtk.FileDialog(title=_("Choose Folder") if is_folder else _("Choose File"))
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
        self.mp_row.set_subtitle(_("{path} (Vaccine: {status})", path=path, status=st))

    def _set_wifi_dir(self, path: str) -> None:
        self._wifi_dir = path
        self.wifi_row.set_subtitle(path)

    # ---- Vault Ultra ----
    def _on_vault_encrypt(self, *_args) -> None:
        if not self._vault_source:
            self.console.append_line(_("[WARN] Select a source file or folder first."))
            return
        pwd = self.vault_pwd.get_text()
        if not pwd:
            self.console.append_line(_("[WARN] Enter a master passphrase."))
            return
        dlg = Gtk.FileDialog(title=_("Save Exclusive .avlt Container"), initial_name=os.path.basename(self._vault_source.rstrip("/")) + ".avlt")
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
        self.console.set_progress(15.0, _("Encrypting with AndroVault Ultra (Scrypt + ChaCha20 + AES-GCM)…"))

        def _worker() -> None:
            try:
                info = encrypt_to_vault(src, out_path, pwd)
                self.console.set_progress(100.0, _("Vault Ultra created"))
                self.console.append_line(
                    _("[OK] {cipher} | Source: {name} ({size}) | Output: {out}", cipher=info["cipher"], name=info["original_name"], size=format_bytes(int(info["vault_size"])), out=out_path)
                )
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(_("[ERROR Vault] {err}", err=exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_vault_decrypt(self, *_args) -> None:
        if not self._vault_source or not self._vault_source.lower().endswith(".avlt"):
            self.console.append_line(_("[WARN] Select an encrypted .avlt file."))
            return
        pwd = self.vault_pwd.get_text()
        if not pwd:
            self.console.append_line(_("[WARN] Enter the master passphrase."))
            return
        dlg = Gtk.FileDialog(title=_("Destination Folder to Restore"))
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
        self.console.set_progress(20.0, _("Verifying signature and decrypting Vault Ultra…"))

        def _worker() -> None:
            try:
                info = decrypt_from_vault(avlt_path, out_dir, pwd)
                self.console.set_progress(100.0, _("Decrypted: {name}", name=info["original_name"]))
                self.console.append_line(_("[OK] Restored to {out}", out=info["output"]))
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(_("[ERROR Vault] {err}", err=exc))

        threading.Thread(target=_worker, daemon=True).start()

    # ---- LUKS2 ----
    def _on_luks_format(self, *_args) -> None:
        dev = self.luks_usb.get_selected_device()
        dry = self.luks_dry_row.get_active()
        pwd = self.luks_pwd_row.get_text()
        if not pwd:
            self.console.append_line(_("[WARN] Enter a LUKS2 passphrase."))
            return
        if not dev and not dry:
            self.console.append_line(_("[WARN] Connect a USB drive."))
            return
        target = dev.path if dev else "/dev/sdz"
        pnum = str(int(self.luks_part_row.get_value()))
        fs = ["ext4", "exfat", "fat32"][self.luks_fs_row.get_selected()]

        def _go() -> None:
            args = ["luks-format", "--device", target, "--number", pnum, "--fs", fs, "--passphrase", pwd]
            if dry:
                args.append("--dry-run")
            self._run_helper("LUKS2 Encrypt Partition", args)

        if dry:
            _go()
        else:
            confirm_destructive_action(
                self._get_window(),
                _("Encrypt partition {pnum} with LUKS2?", pnum=pnum),
                _("All existing data on partition {pnum} of {target} will be destroyed.", pnum=pnum, target=target),
                _("Yes, Encrypt"),
                _go,
            )

    def _on_luks_open(self, *_args) -> None:
        dev = self.luks_usb.get_selected_device()
        dry = self.luks_dry_row.get_active()
        pwd = self.luks_pwd_row.get_text()
        if not pwd or (not dev and not dry):
            self.console.append_line(_("[WARN] USB drive and LUKS2 passphrase are required."))
            return
        args = [
            "luks-open",
            "--device",
            dev.path if dev else "/dev/sdz",
            "--number",
            str(int(self.luks_part_row.get_value())),
            "--mapper",
            self.luks_mapper_row.get_text().strip() or "androfus_luks",
            "--passphrase",
            pwd,
        ]
        if dry:
            args.append("--dry-run")
        self._run_helper("Unlock LUKS2 Volume", args)

    def _on_luks_close(self, *_args) -> None:
        args = ["luks-close", "--mapper", self.luks_mapper_row.get_text().strip() or "androfus_luks"]
        if self.luks_dry_row.get_active():
            args.append("--dry-run")
        self._run_helper("Lock LUKS2 Volume", args)

    # ---- Policy & USBGuard ----
    def _on_eval_policy(self, *_args) -> None:
        self.console.clear()
        for item in evaluate_connected_usb_policy():
            self.console.append_line(f"[{item['status']}] {item['vid_pid']}  {item['product']} ({item['sys_name']})")

    def _on_set_vid_policy(self, allow: bool) -> None:
        vp = self.vid_pid_row.get_text().strip()
        if ":" not in vp:
            self.console.append_line(_("[WARN] Enter a valid VID:PID (e.g. 0781:5581)."))
            return
        if allow:
            authorize_vid_pid(vp)
            self.console.append_line(_("[OK] {vp} added to Authorized Whitelist.", vp=vp))
        else:
            block_vid_pid(vp)
            self.console.append_line(_("[BLOCKED] {vp} added to Blocked Blacklist.", vp=vp))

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
            self.console.append_line(_("[WARN] Select the USB folder first."))
            return
        res = apply_autorun_vaccine(self._mountpoint)
        self.mp_row.set_subtitle(_("{path} (Vaccine: {status})", path=self._mountpoint, status=res["status"]))
        self.console.append_line(_("[OK] autorun.inf vaccine enabled at {path}", path=res["path"]))

    def _on_scan_malware(self, *_args) -> None:
        if not self._mountpoint:
            return
        self.console.clear()
        findings = scan_usb_malware(self._mountpoint)
        self._findings = [f.path for f in findings]
        if not findings:
            self.console.append_line(_("[OK] 0 heuristic threats detected."))
        else:
            for f in findings:
                self.console.append_line(f"[{f.severity}] {f.reason}: {f.path} ({format_bytes(f.size_bytes)})")

    def _on_quarantine(self, *_args) -> None:
        if not self._mountpoint or not self._findings:
            self.console.append_line(_("[INFO] Run the heuristic scanner first."))
            return
        cnt, moved = quarantine_files(self._mountpoint, self._findings)
        self._findings = []
        self.console.append_line(_("[OK] {cnt} file(s) moved to .androfus_quarantine: {moved}", cnt=cnt, moved=moved))

    def _on_clamav(self, *_args) -> None:
        target = self._mountpoint
        if not target:
            self.console.append_line(_("[WARN] Select a USB folder to scan."))
            return
        self.console.clear()
        self.console.set_progress(25.0, _("Running ClamAV…"))

        def _worker() -> None:
            ok, out = scan_with_clamav(target)
            self.console.set_progress(100.0, _("ClamAV finished") if ok else _("ClamAV warning/finding"))
            for ln in out.splitlines():
                self.console.append_line(ln)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_verify_gpg(self, *_args) -> None:
        if not self._gpg_img or not self._gpg_sig:
            self.console.append_line(_("[WARN] Select both image and .sig/.asc signature file."))
            return
        self.console.clear()
        ok, out = verify_image_gpg_signature(self._gpg_img, self._gpg_sig)
        header = _("[VALID SIGNATURE]") if ok else _("[GPG ERROR]")
        self.console.append_line(f"{header}\n{out}")

    def _on_list_hid(self, *_args) -> None:
        self.console.clear()
        devs = list_usb_hid_devices()
        if not devs:
            self.console.append_line(_("No HID interfaces detected."))
        for d in devs:
            self.console.append_line(f"• {d.sys_name} [{d.vid_pid}] {d.manufacturer} {d.product} — {d.interface_info}")

    def _on_toggle_badusb(self, *_args) -> None:
        if self._badusb_monitor and self._badusb_monitor.is_running:
            self._badusb_monitor.stop()
            self._badusb_monitor = None
            self.badusb_btn.set_label(_("Enable Guard"))
            self.console.append_line(_("[BadUSB] Guard stopped."))
            return
        self._badusb_monitor = BadUsbMonitor(lambda msg: self.console.append_line(msg))
        self._badusb_monitor.start()
        self.badusb_btn.set_label(_("Stop Guard"))

    # ---- Ghost RO Mount & Wi-Fi USB ----
    def _on_mount_ro(self, *_args) -> None:
        src = self.ro_src_row.get_text().strip()
        mp = self.ro_mp_row.get_text().strip() or "/mnt/androfus_ro"
        if not src:
            self.console.append_line(_("[WARN] Enter an ISO/IMG file or /dev/sdX1 partition."))
            return
        args = ["mount-ro", "--source", src, "--mountpoint", mp]
        if self.ro_loop_row.get_active():
            args.append("--loop")
        self._run_helper("Read-Only Mount", args)

    def _on_unmount_ro(self, *_args) -> None:
        mp = self.ro_mp_row.get_text().strip() or "/mnt/androfus_ro"
        self._run_helper("Unmount", ["unmount-path", "--mountpoint", mp])

    def _on_list_mounts(self, *_args) -> None:
        self.console.clear()
        mounts = list_active_mounts(filter_prefix="/mnt")
        for m in mounts or []:
            self.console.append_line(f"{m.source} -> {m.target} ({m.fstype}, {m.options})")
        if not mounts:
            self.console.append_line(_("No active mounts under /mnt."))

    def _on_toggle_wifi(self, *_args) -> None:
        if self._wifi_server and self._wifi_server.is_running:
            self._wifi_server.stop()
            self._wifi_server = None
            self.wifi_btn.set_label(_("Start LAN Server"))
            self.wifi_status_row.set_subtitle(_("Stopped"))
            self.console.append_line(_("[Wi-Fi USB] Server stopped."))
            return
        if not self._wifi_dir:
            self.console.append_line(_("[WARN] Choose a folder first."))
            return
        srv = WifiUsbServer(
            self._wifi_dir,
            port=int(self.wifi_port.get_value()),
            pin=self.wifi_pin.get_text().strip(),
            log_cb=lambda ln: self.console.append_line(f"[HTTP] {ln}"),
        )
        srv.start()
        self._wifi_server = srv
        self.wifi_btn.set_label(_("Stop LAN Server"))
        self.wifi_status_row.set_subtitle(_("Active at {url}", url=srv.url))
        self.console.append_line(_("[Wi-Fi USB] Serving at {url}", url=srv.url))

    def _run_helper(self, title: str, args: list[str]) -> None:
        self.console.clear()
        t_lbl = _(title)
        self.console.set_progress(15.0, f"{t_lbl}…")

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 50.0)), str(ev.get("message", t_lbl)))

            code, result, err = run_privileged_helper(args, on_event=_ev)
            if code == 0:
                self.console.set_progress(100.0, _("{title} completed", title=t_lbl))
                if result:
                    self.console.append_line(f"[OK] {result}")
            else:
                self.console.append_line(_("[ERROR] {err}", err=err or result))

        threading.Thread(target=_worker, daemon=True).start()

    def cleanup(self) -> None:
        if self._badusb_monitor and self._badusb_monitor.is_running:
            self._badusb_monitor.stop()
        if self._wifi_server and self._wifi_server.is_running:
            self._wifi_server.stop()
