"""Module 15: One-Click Reports (JSON/CSV/TXT/PDF), Concurrent Task Queue, Self-Test, Scripts, Branding & Language."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.config import get_app_name, get_language_setting, set_app_name, set_language_setting  # noqa: E402
from androfus.core.i18n import LANGUAGE_CHOICES, tr as _  # noqa: E402
from androfus.core.kernel_lab import run_system_self_test  # noqa: E402
from androfus.core.reports_lab import collect_full_system_report, export_report  # noqa: E402
from androfus.core.script_lab import SCRIPT_PRESETS, run_script  # noqa: E402
from androfus.core.task_queue import TaskQueueManager  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class ManagementView(Gtk.ScrolledWindow):
    """One-click reports, concurrent task queue, scripts, Self-Test, app branding & language."""

    def __init__(
        self,
        get_window,
        task_queue: TaskQueueManager,
        on_rename_app: Callable[[str], None],
    ) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._task_queue = task_queue
        self._on_rename_app = on_rename_app

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # ---- 1. Application Branding & Language ----
        ngrp = Adw.PreferencesGroup(
            title=_("1. Customize Application Name & Interface Language"),
            description=_("Rename the suite title across GUI, TUI, and reports, and pick Automatic (System) or manual language."),
        )
        self.name_row = Adw.EntryRow(title=_("USB suite display name"))
        self.name_row.set_text(get_app_name())
        save_name_btn = Gtk.Button(label=_("Apply Name"))
        save_name_btn.set_valign(Gtk.Align.CENTER)
        save_name_btn.add_css_class("suggested-action")
        save_name_btn.connect("clicked", self._on_save_name)
        self.name_row.add_suffix(save_name_btn)
        ngrp.add(self.name_row)

        lang_labels = [_(lbl) for _code, lbl in LANGUAGE_CHOICES]
        self.lang_row = Adw.ComboRow(
            title=_("Interface language"),
            model=Gtk.StringList.new(lang_labels),
        )
        cur_lang = get_language_setting()
        codes = [code for code, _lbl in LANGUAGE_CHOICES]
        if cur_lang in codes:
            self.lang_row.set_selected(codes.index(cur_lang))
        save_lang_btn = Gtk.Button(label=_("Apply Language"))
        save_lang_btn.set_valign(Gtk.Align.CENTER)
        save_lang_btn.connect("clicked", self._on_save_lang)
        self.lang_row.add_suffix(save_lang_btn)
        ngrp.add(self.lang_row)
        root.append(ngrp)

        # ---- 2. One-Click Complete Reports ----
        rgrp = Adw.PreferencesGroup(
            title=_("2. One-Click Complete USB, Hardware & Audit Reports"),
            description=_("Export connected USB drives, bus descriptors, security policy, benchmarks, and Self-Test results."),
        )
        rep_row = Adw.ActionRow(title=_("Export comprehensive report"), subtitle=_("Select target format"))
        rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rb.set_valign(Gtk.Align.CENTER)
        for fmt in ("pdf", "json", "csv", "txt"):
            btn = Gtk.Button(label=fmt.upper())
            if fmt == "pdf":
                btn.add_css_class("suggested-action")
            btn.connect("clicked", lambda _b, f=fmt: self._on_export_report(f))
            rb.append(btn)
        rep_row.add_suffix(rb)
        rgrp.add(rep_row)
        root.append(rgrp)

        # ---- 3. Concurrent Operations & Task Queue ----
        qgrp = Adw.PreferencesGroup(title=_("3. Concurrent Operations & Background Task Queue"))
        q_act = Adw.ActionRow(title=_("In-memory queue status"))
        qb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        qb.set_valign(Gtk.Align.CENTER)
        q_rf = Gtk.Button(label=_("Refresh Queue"))
        q_rf.connect("clicked", lambda *_: self._refresh_queue())
        q_demo = Gtk.Button(label=_("Queue Self-Test"))
        q_demo.connect("clicked", self._on_enqueue_self_test)
        qb.append(q_rf)
        qb.append(q_demo)
        q_act.add_suffix(qb)
        qgrp.add(q_act)
        root.append(qgrp)

        # ---- 4. Self-Test & Script Runner ----
        sgrp = Adw.PreferencesGroup(title=_("4. System Self-Test & Safe Bash Automation"))
        self.preset_combo = Adw.ComboRow(
            title=_("Safe built-in script preset"),
            model=Gtk.StringList.new([_(p.title) for p in SCRIPT_PRESETS]),
        )
        run_s_btn = Gtk.Button(label=_("Run"))
        run_s_btn.set_valign(Gtk.Align.CENTER)
        run_s_btn.add_css_class("suggested-action")
        run_s_btn.connect("clicked", self._on_run_preset)
        self.preset_combo.add_suffix(run_s_btn)
        sgrp.add(self.preset_combo)

        st_row = Adw.ActionRow(title=_("Run quick USB dependency Self-Test"))
        st_btn = Gtk.Button(label=_("Check Dependencies"))
        st_btn.set_valign(Gtk.Align.CENTER)
        st_btn.connect("clicked", self._on_self_test)
        st_row.add_suffix(st_btn)
        sgrp.add(st_row)
        root.append(sgrp)

        self.console = ConsoleProgressBox(title=_("Reports / Task Queue / Scripts"))
        root.append(self.console)

        self._task_queue.add_listener(lambda: GLib.idle_add(self._on_queue_tick))

    def _on_queue_tick(self) -> bool:
        return False

    def _on_save_name(self, *_args) -> None:
        saved = set_app_name(self.name_row.get_text())
        self.name_row.set_text(saved)
        self._on_rename_app(saved)
        self.console.append_line(_("[OK] Application name updated to: {name}", name=saved))

    def _on_save_lang(self, *_args) -> None:
        code = LANGUAGE_CHOICES[self.lang_row.get_selected()][0]
        saved = set_language_setting(code)
        self.console.append_line(_("Language saved ({lang}). Restart the application to apply across all views.", lang=saved))

    def _on_export_report(self, fmt: str) -> None:
        dlg = Gtk.FileDialog(title=_("Save Report ({fmt})", fmt=fmt.upper()), initial_name=f"androfus_report.{fmt}")
        dlg.save(self._get_window(), None, lambda d, r: self._finish_export(d, r, fmt))

    def _finish_export(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, fmt: str) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        out_path = gf.get_path()
        self.console.clear()
        self.console.set_progress(25.0, _("Generating {fmt} report…", fmt=fmt.upper()))

        def _worker() -> None:
            rep = collect_full_system_report()
            written = export_report(rep, out_path, fmt=fmt)
            self.console.set_progress(100.0, _("Report exported"))
            self.console.append_line(_("[OK] Report saved to: {path}", path=written))

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_queue(self) -> None:
        self.console.clear()
        tasks = self._task_queue.list_tasks()
        if not tasks:
            self.console.append_line(_("Queue is empty. Background jobs will appear here."))
            return
        for t in tasks:
            self.console.append_line(f"[{t.id}] {t.status} ({t.percent:.0f}%) — {t.name}: {t.message}")

    def _on_enqueue_self_test(self, *_args) -> None:
        def _job(cb) -> None:
            cb(20.0, _("Checking USB ecosystem binaries…"), 0.0)
            checks = run_system_self_test()
            ok = sum(1 for c in checks if c.status == "OK")
            cb(100.0, _("{ok}/{total} checks OK", ok=ok, total=len(checks)), 0.0)

        tid = self._task_queue.submit(_("USB Self-Test"), _job)
        self.console.append_line(_("[Queue] Job enqueued: {tid}", tid=tid))

    def _on_self_test(self, *_args) -> None:
        self.console.clear()
        for c in run_system_self_test():
            self.console.append_line(f"[{c.status}] {c.category} / {c.name}: {c.detail}")

    def _on_run_preset(self, *_args) -> None:
        preset = SCRIPT_PRESETS[self.preset_combo.get_selected()]
        self.console.clear()
        self.console.set_progress(15.0, _(preset.title))

        def _worker() -> None:
            code, _out = run_script(preset.code, on_line=lambda ln: self.console.append_line(ln))
            self.console.set_progress(100.0, _("Script finished (exit={code})", code=code))

        threading.Thread(target=_worker, daemon=True).start()
