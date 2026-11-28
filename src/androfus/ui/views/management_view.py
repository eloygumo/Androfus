"""Module 15: One-Click Reports (JSON/CSV/TXT/PDF), Concurrent Task Queue, Self-Test, Scripts & Rename App."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.config import get_app_name, set_app_name  # noqa: E402
from androfus.core.kernel_lab import run_system_self_test  # noqa: E402
from androfus.core.reports_lab import collect_full_system_report, export_report  # noqa: E402
from androfus.core.script_lab import SCRIPT_PRESETS, run_script  # noqa: E402
from androfus.core.task_queue import TaskQueueManager  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox  # noqa: E402


class ManagementView(Gtk.ScrolledWindow):
    """Informes completos en 1 clic, cola de tareas concurrentes, scripts, Self-Test y personalización del nombre."""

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

        # ---- 1. Nombre personalizado de la aplicación ----
        ngrp = Adw.PreferencesGroup(
            title="1. Personalizar nombre e identidad de la aplicación",
            description="Cambia el título mostrado en la barra superior, el panel principal y los informes exportados.",
        )
        self.name_row = Adw.EntryRow(title="Nombre de la suite USB")
        self.name_row.set_text(get_app_name())
        save_name_btn = Gtk.Button(label="Aplicar nombre")
        save_name_btn.set_valign(Gtk.Align.CENTER)
        save_name_btn.add_css_class("suggested-action")
        save_name_btn.connect("clicked", self._on_save_name)
        self.name_row.add_suffix(save_name_btn)
        ngrp.add(self.name_row)
        root.append(ngrp)

        # ---- 2. Informes completos en un clic ----
        rgrp = Adw.PreferencesGroup(
            title="2. Informes completos de USB, Hardware y Auditoría en un clic",
            description="Exporta discos USB, descriptores del bus, política de seguridad, benchmarks y Self-Test.",
        )
        rep_row = Adw.ActionRow(title="Exportar informe integral", subtitle="Elige formato destino")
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

        # ---- 3. Cola de operaciones simultáneas ----
        qgrp = Adw.PreferencesGroup(title="3. Cola de tareas y operaciones simultáneas")
        q_act = Adw.ActionRow(title="Estado de la cola en memoria")
        qb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        qb.set_valign(Gtk.Align.CENTER)
        q_rf = Gtk.Button(label="Actualizar cola")
        q_rf.connect("clicked", lambda *_: self._refresh_queue())
        q_demo = Gtk.Button(label="Encolar Self-Test")
        q_demo.connect("clicked", self._on_enqueue_self_test)
        qb.append(q_rf)
        qb.append(q_demo)
        q_act.add_suffix(qb)
        qgrp.add(q_act)
        root.append(qgrp)

        # ---- 4. Self-Test & Ejecutor de Scripts ----
        sgrp = Adw.PreferencesGroup(title="4. Autodiagnóstico del Sistema y Automatización Bash")
        self.preset_combo = Adw.ComboRow(
            title="Script predefinido seguro",
            model=Gtk.StringList.new([p.title for p in SCRIPT_PRESETS]),
        )
        run_s_btn = Gtk.Button(label="Ejecutar")
        run_s_btn.set_valign(Gtk.Align.CENTER)
        run_s_btn.add_css_class("suggested-action")
        run_s_btn.connect("clicked", self._on_run_preset)
        self.preset_combo.add_suffix(run_s_btn)
        sgrp.add(self.preset_combo)

        st_row = Adw.ActionRow(title="Ejecutar Self-Test rápido de dependencias USB")
        st_btn = Gtk.Button(label="Comprobar dependencias")
        st_btn.set_valign(Gtk.Align.CENTER)
        st_btn.connect("clicked", self._on_self_test)
        st_row.add_suffix(st_btn)
        sgrp.add(st_row)
        root.append(sgrp)

        self.console = ConsoleProgressBox(title="Informes / Cola de tareas / Scripts")
        root.append(self.console)

        self._task_queue.add_listener(lambda: GLib.idle_add(self._on_queue_tick))

    def _on_queue_tick(self) -> bool:
        return False

    def _on_save_name(self, *_args) -> None:
        saved = set_app_name(self.name_row.get_text())
        self.name_row.set_text(saved)
        self._on_rename_app(saved)
        self.console.append_line(f"[OK] Nombre de la aplicación actualizado a: {saved}")

    def _on_export_report(self, fmt: str) -> None:
        dlg = Gtk.FileDialog(title=f"Guardar informe ({fmt.upper()})", initial_name=f"androfus_report.{fmt}")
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
        self.console.set_progress(25.0, f"Generando informe {fmt.upper()}…")

        def _worker() -> None:
            rep = collect_full_system_report()
            written = export_report(rep, out_path, fmt=fmt)
            self.console.set_progress(100.0, "Informe exportado")
            self.console.append_line(f"[OK] Informe guardado en: {written}")

        threading.Thread(target=_worker, daemon=True).start()

    def _refresh_queue(self) -> None:
        self.console.clear()
        tasks = self._task_queue.list_tasks()
        if not tasks:
            self.console.append_line("Cola vacía. Las operaciones en segundo plano aparecerán aquí.")
            return
        for t in tasks:
            self.console.append_line(f"[{t.id}] {t.status} ({t.percent:.0f}%) — {t.name}: {t.message}")

    def _on_enqueue_self_test(self, *_args) -> None:
        def _job(cb) -> None:
            cb(20.0, "Comprobando binarios del ecosistema USB…", 0.0)
            checks = run_system_self_test()
            ok = sum(1 for c in checks if c.status == "OK")
            cb(100.0, f"{ok}/{len(checks)} comprobaciones OK", 0.0)

        tid = self._task_queue.submit("Self-Test USB", _job)
        self.console.append_line(f"[Cola] Tarea encolada: {tid}")

    def _on_self_test(self, *_args) -> None:
        self.console.clear()
        for c in run_system_self_test():
            self.console.append_line(f"[{c.status}] {c.category} / {c.name}: {c.detail}")

    def _on_run_preset(self, *_args) -> None:
        preset = SCRIPT_PRESETS[self.preset_combo.get_selected()]
        self.console.clear()
        self.console.set_progress(15.0, preset.title)

        def _worker() -> None:
            code, _out = run_script(preset.code, on_line=lambda ln: self.console.append_line(ln))
            self.console.set_progress(100.0, f"Script finalizado (exit={code})")

        threading.Thread(target=_worker, daemon=True).start()
