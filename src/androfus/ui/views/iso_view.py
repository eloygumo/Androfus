"""Module 1: USB Image Flasher view (ISO/IMG/RAW/Compressed, Multi-USB, Win11, Persistence & ETA)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import BlockDevice, format_bytes, list_usb_disks  # noqa: E402
from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.iso import IsoInfo, inspect_image  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class IsoFlasherView(Gtk.ScrolledWindow):
    """Flash ISO, IMG, RAW & compressed images to single or multiple USB drives with Win11 & persistence."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._iso_path: str | None = None
        self._iso_info: IsoInfo | None = None
        self._busy = False
        self._multi_checks: list[tuple[BlockDevice, Gtk.CheckButton]] = []

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # 1. Target USB (single or multi)
        self.usb_group = UsbSelectorGroup(title=_("1. Primary USB Drive"))
        root.append(self.usb_group)

        self.multi_group = Adw.PreferencesGroup(
            title=_("Simultaneous Multi-USB Flashing (Optional)"),
            description=_("Check multiple USB drives to write the same ISO/IMG/RAW image simultaneously."),
        )
        ref_multi = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        ref_multi.add_css_class("flat")
        ref_multi.connect("clicked", lambda *_: self._refresh_multi_targets())
        self.multi_group.set_header_suffix(ref_multi)
        self._multi_rows: list[Gtk.Widget] = []
        root.append(self.multi_group)
        self._refresh_multi_targets()

        # 2. Image Selection & Analysis
        iso_group = Adw.PreferencesGroup(title=_("2. ISO / IMG / RAW / Compressed Image (.gz, .xz, .zst, .zip)"))
        self.iso_row = Adw.ActionRow(
            title=_("No image selected"),
            subtitle=_("Supports ISO, IMG, RAW, and on-the-fly automatic decompression."),
        )
        pick_btn = Gtk.Button(label=_("Select Image…"))
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.add_css_class("suggested-action")
        pick_btn.connect("clicked", self._on_pick_iso)
        self.iso_row.add_suffix(pick_btn)
        iso_group.add(self.iso_row)

        self.badge_row = Adw.ActionRow(
            title=_("OS & Secure Boot Detection"),
            subtitle=_("Select an image to analyze"),
        )
        self.kind_badge = Gtk.Label(label=_("Not analyzed"))
        self.kind_badge.set_valign(Gtk.Align.CENTER)
        self.kind_badge.add_css_class("androfus-badge")
        self.sb_badge = Gtk.Label(label="UEFI/BIOS")
        self.sb_badge.set_valign(Gtk.Align.CENTER)
        self.sb_badge.add_css_class("androfus-badge")
        self.badge_row.add_suffix(self.sb_badge)
        self.badge_row.add_suffix(self.kind_badge)
        iso_group.add(self.badge_row)
        root.append(iso_group)

        # 3. Options
        opts_group = Adw.PreferencesGroup(title=_("3. Flash Configuration"))
        self.mode_row = Adw.ComboRow(
            title=_("Write mode"),
            model=Gtk.StringList.new([
                _("Direct RAW / DD image (Linux Live, Rescue, .img/.gz/.xz/.zst)"),
                _("Windows 10/11 Installer (UEFI/BIOS + Split WIM)"),
                _("Simultaneous Multi-USB flash (all checked drives above)"),
            ]),
        )
        self.mode_row.connect("notify::selected", self._on_mode_changed)
        opts_group.add(self.mode_row)

        self.scheme_row = Adw.ComboRow(
            title=_("Partition scheme (Windows)"),
            model=Gtk.StringList.new([_("GPT (Modern UEFI)"), _("MBR (Legacy BIOS + UEFI)")]),
        )
        opts_group.add(self.scheme_row)

        self.label_row = Adw.EntryRow(title=_("Volume label (Windows)"))
        self.label_row.set_text("ANDROFUS_WIN")
        opts_group.add(self.label_row)

        self.bypass_row = Adw.SwitchRow(
            title=_("Windows 11 Requirements Bypass"),
            subtitle=_("Inject autounattend.xml (TPM 2.0, Secure Boot, RAM & OOBE NRO)"),
            active=True,
        )
        opts_group.add(self.bypass_row)

        self.verify_row = Adw.SwitchRow(
            title=_("Automatic SHA-256 verification after write"),
            subtitle=_("Re-read the USB drive on completion and estimate remaining time (ETA)"),
            active=True,
        )
        opts_group.add(self.verify_row)

        self.persistence_row = Adw.SwitchRow(
            title=_("Create Linux Live persistence partition (ext4)"),
            subtitle=_("Use remaining free space at the end of the drive to persist Live changes"),
            active=False,
        )
        opts_group.add(self.persistence_row)

        self.dry_run_row = Adw.SwitchRow(
            title=_("Simulation mode (--dry-run)"),
            subtitle=_("Test the full workflow without modifying any USB drives"),
            active=False,
        )
        opts_group.add(self.dry_run_row)
        root.append(opts_group)

        self._on_mode_changed()

        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, halign=Gtk.Align.END)
        self.flash_btn = Gtk.Button(label=_("Start USB Flash"))
        self.flash_btn.add_css_class("suggested-action")
        self.flash_btn.connect("clicked", self._on_flash_clicked)
        action_bar.append(self.flash_btn)
        root.append(action_bar)

        self.console = ConsoleProgressBox(title=_("Progress, Speed & ETA"))
        root.append(self.console)

    def _refresh_multi_targets(self) -> None:
        for r in self._multi_rows:
            self.multi_group.remove(r)
        self._multi_rows.clear()
        self._multi_checks.clear()

        try:
            devs = list_usb_disks()
        except Exception:  # noqa: BLE001
            devs = []
        if not devs:
            r = Adw.ActionRow(title=_("No removable USB drives connected"))
            self.multi_group.add(r)
            self._multi_rows.append(r)
            return

        for d in devs:
            r = Adw.ActionRow(
                title=d.display_name,
                subtitle=_("Transport: {transport}", transport=d.transport or "usb"),
            )
            chk = Gtk.CheckButton()
            chk.set_valign(Gtk.Align.CENTER)
            r.add_prefix(chk)
            self.multi_group.add(r)
            self._multi_rows.append(r)
            self._multi_checks.append((d, chk))

    def _on_mode_changed(self, *_args) -> None:
        mode = self.mode_row.get_selected()
        is_windows = mode == 1
        self.scheme_row.set_visible(is_windows)
        self.label_row.set_visible(is_windows)
        self.bypass_row.set_visible(is_windows)
        self.verify_row.set_visible(not is_windows)
        self.persistence_row.set_visible(mode == 0)

    def _on_pick_iso(self, *_args) -> None:
        dialog = Gtk.FileDialog(title=_("Select ISO / IMG / RAW / Compressed Image"))
        dialog.open(self._get_window(), None, self._on_iso_selected)

    def _on_iso_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        path = gfile.get_path()
        self._iso_path = path
        self.iso_row.set_title(gfile.get_basename() or path)
        self.iso_row.set_subtitle(path)
        self.kind_badge.set_label(_("Analyzing…"))

        def _inspect() -> None:
            try:
                info = inspect_image(path)
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(self.badge_row.set_subtitle, _("Error: {err}", err=exc))
                return
            GLib.idle_add(self._apply_iso_info, info)

        threading.Thread(target=_inspect, daemon=True).start()

    def _apply_iso_info(self, info: IsoInfo) -> bool:
        self._iso_info = info
        self.badge_row.set_subtitle(f"{info.os_family} — {info.summary} ({format_bytes(info.size_bytes)})")
        self.kind_badge.set_label(f"{info.kind.upper()}" + (f" ({info.compression.upper()})" if info.compression != "none" else ""))
        self.sb_badge.set_label(_("Secure Boot OK") if info.secure_boot_capable else "UEFI / BIOS")
        if self.mode_row.get_selected() != 2:
            self.mode_row.set_selected(1 if info.recommended_mode == "windows" else 0)
        return False

    def _on_flash_clicked(self, *_args) -> None:
        if self._busy:
            return
        if not self._iso_path:
            self.console.append_line(_("[WARN] Select an image file first."))
            return

        dry_run = self.dry_run_row.get_active()
        mode = self.mode_row.get_selected()
        if mode == 2:
            selected_devs = [d.path for d, chk in self._multi_checks if chk.get_active()]
            if not selected_devs:
                if dry_run:
                    selected_devs = ["/dev/sdX_sim1", "/dev/sdY_sim2"]
                else:
                    self.console.append_line(_("[WARN] Check at least one USB drive in the Multi-USB list."))
                    return
            if dry_run:
                self._start_flash(selected_devs, dry_run=True)
                return
            confirm_destructive_action(
                self._get_window(),
                _("Flash simultaneously to {count} USB drive(s)?", count=len(selected_devs)),
                _("All data will be erased on:\n{targets}", targets="\n".join(selected_devs)),
                _("Flash All"),
                lambda: self._start_flash(selected_devs, dry_run=False),
            )
            return

        dev = self.usb_group.get_selected_device()
        if dev is None and not dry_run:
            self.console.append_line(_("[WARN] No USB drive connected."))
            return
        dev_path = dev.path if dev else "/dev/sdX_sim"
        if dry_run:
            self._start_flash([dev_path], dry_run=True)
            return
        confirm_destructive_action(
            self._get_window(),
            _("Erase and flash this USB drive?"),
            _("All data on {device} will be permanently lost.", device=dev.display_name),
            _("Yes, Flash USB"),
            lambda: self._start_flash([dev_path], dry_run=False),
        )

    def _start_flash(self, device_paths: list[str], dry_run: bool) -> None:
        self._busy = True
        self.flash_btn.set_sensitive(False)
        self.console.clear()
        mode = self.mode_row.get_selected()
        assert self._iso_path is not None

        if mode == 2:
            args = ["flash-multi", "--iso", self._iso_path, "--devices", *device_paths]
            if self.verify_row.get_active():
                args.append("--verify")
        elif mode == 1:
            scheme = "gpt" if self.scheme_row.get_selected() == 0 else "mbr"
            label = self.label_row.get_text().strip() or "ANDROFUS_WIN"
            args = ["flash-windows", "--iso", self._iso_path, "--device", device_paths[0], "--scheme", scheme, "--label", label]
            if not self.bypass_row.get_active():
                args.append("--no-bypass")
        else:
            args = ["flash-raw", "--iso", self._iso_path, "--device", device_paths[0]]
            if self.verify_row.get_active():
                args.append("--verify")

        if dry_run:
            args.append("--dry-run")

        add_pers = (mode == 0) and self.persistence_row.get_active()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _on_event(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))
                elif ev.get("type") == "log":
                    self.console.append_line(str(ev.get("message", "")))

            code, result, err = run_privileged_helper(args, on_event=_on_event)
            if code == 0 and result and result.get("ok"):
                self.console.append_line(_("[OK] Primary write completed."))
                if add_pers:
                    p_args = ["linux-persistence", "--device", device_paths[0]] + (["--dry-run"] if dry_run else [])
                    self.console.append_line(f"$ androfus-helper {' '.join(p_args)}")
                    pc, pr, pe = run_privileged_helper(p_args)
                    detail = pr.get("data") if pc == 0 and pr else pe
                    self.console.append_line(_("[PERSISTENCE] {detail}", detail=detail))
                self.console.set_progress(100.0, _("Operation completed successfully."), 0.0)
            else:
                self.console.set_progress(0.0, _("Error ({code})", code=code), 0.0)
                self.console.append_line(_("[ERROR] {err}", err=err))
            GLib.idle_add(self._finish_flash)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_flash(self) -> bool:
        self._busy = False
        self.flash_btn.set_sensitive(True)
        self.usb_group.refresh()
        self._refresh_multi_targets()
        return False
