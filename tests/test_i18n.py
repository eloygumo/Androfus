"""Tests for automatic Linux system localization (English default + Spanish catalog)."""

from __future__ import annotations

import ast
import curses
import io
import json
import os
import pathlib
import string
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from androfus.core.config import get_language_setting, set_language_setting
from androfus.core.i18n import (
    clear_i18n_cache,
    detect_system_language,
    get_active_language,
)
from androfus.main import main as cli_main
from androfus.tui import TuiState, render_tui

SRC_ROOT = pathlib.Path(__file__).resolve().parents[1] / "src" / "androfus"
ES_CATALOG_PATH = SRC_ROOT / "core" / "locales" / "es.json"


class _FakeWin:
    """Minimal curses window mock for EN/ES TUI rendering checks."""

    def __init__(self, height: int, width: int) -> None:
        self.height = height
        self.width = width
        self.grid = [[" " for _ in range(width)] for _ in range(height)]

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width

    def erase(self) -> None:
        self.grid = [[" " for _ in range(self.width)] for _ in range(self.height)]

    def addstr(self, y: int, x: int, text: str, _attr: int = 0) -> None:
        if y < 0 or y >= self.height or x < 0 or x >= self.width:
            raise curses.error("out of bounds")
        for idx, ch in enumerate(text):
            cx = x + idx
            if cx >= self.width:
                raise curses.error("line overflow")
            if y == self.height - 1 and cx == self.width - 1:
                raise curses.error("bottom-right cell write")
            self.grid[y][cx] = ch

    def refresh(self) -> None:
        pass

    def rendered_text(self) -> str:
        return "\n".join("".join(row) for row in self.grid)


_ATTRS = {
    k: 0
    for k in (
        "accent",
        "green",
        "border",
        "border_focus",
        "highlight",
        "bar",
        "text",
        "dim",
        "muted_badge",
        "warn",
    )
}


class I18nTestCase(unittest.TestCase):
    def setUp(self) -> None:
        clear_i18n_cache()

    def test_detect_system_language_defaults_to_english(self) -> None:
        cases = [
            ({"LANG": "en_US.UTF-8"}, "en"),
            ({"LC_ALL": "C"}, "en"),
            ({"LC_ALL": "POSIX"}, "en"),
            ({"LANG": "fr_FR.UTF-8"}, "en"),
            ({}, "en"),
            ({"LANG": "es_ES.UTF-8"}, "es"),
            ({"LANG": "es_MX.UTF-8"}, "es"),
            ({"LANGUAGE": "es_AR:en_US", "LANG": "en_US.UTF-8"}, "es"),
            ({"LANGUAGE": "en:es"}, "en"),
            ({"LC_ALL": "en_US.UTF-8", "LANG": "es_ES.UTF-8"}, "en"),
        ]
        for env_map, expected in cases:
            with patch.dict(os.environ, env_map, clear=True):
                self.assertEqual(detect_system_language(), expected, msg=f"env={env_map}")

    def test_active_language_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp:
            base_env = {"XDG_CONFIG_HOME": cfg_tmp, "LANG": "es_ES.UTF-8"}

            # Saved config = auto -> detects Spanish from LANG
            with patch.dict(os.environ, base_env, clear=True):
                set_language_setting("auto")
                clear_i18n_cache()
                self.assertEqual(get_active_language(), "es")

                # English host locale with auto -> defaults to English
                with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "LANG": "en_US.UTF-8"}, clear=True):
                    self.assertEqual(get_active_language(), "en")

                # Explicit saved config overrides system locale
                set_language_setting("en")
                clear_i18n_cache()
                self.assertEqual(get_active_language(), "en")

                # ANDROFUS_LANG overrides saved config
                with patch.dict(os.environ, {**base_env, "ANDROFUS_LANG": "es"}, clear=True):
                    self.assertEqual(get_active_language(), "es")

                set_language_setting("es")
                clear_i18n_cache()
                self.assertEqual(get_active_language(), "es")
                with patch.dict(os.environ, {**base_env, "ANDROFUS_LANG": "en"}, clear=True):
                    self.assertEqual(get_active_language(), "en")

    def test_cli_lang_flag_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp:
            env = {"XDG_CONFIG_HOME": cfg_tmp, "LANG": "en_US.UTF-8"}
            for mode in ("es", "en", "auto"):
                buf = io.StringIO()
                with patch.dict(os.environ, env, clear=True):
                    os.environ.pop("NO_COLOR", None)
                    with redirect_stdout(buf):
                        rc = cli_main(["--lang", mode])
                    clear_i18n_cache()
                    self.assertEqual(rc, 0)
                    self.assertEqual(get_language_setting(), mode)

    def test_help_and_tui_render_english_and_spanish(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp:
            # English via explicit ANDROFUS_LANG=en
            buf_en = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False):
                clear_i18n_cache()
                os.environ.pop("NO_COLOR", None)
                with redirect_stdout(buf_en):
                    self.assertEqual(cli_main(["help"]), 0)
            out_en = buf_en.getvalue()
            self.assertIn("CLI & INTERACTIVE COMMANDS", out_en)
            self.assertIn("15 USB ENGINEERING MODULES", out_en)

            # English via auto + LANG=en_US.UTF-8
            buf_auto_en = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "LANG": "en_US.UTF-8"}, clear=True):
                set_language_setting("auto")
                clear_i18n_cache()
                with redirect_stdout(buf_auto_en):
                    self.assertEqual(cli_main(["help"]), 0)
            self.assertIn("CLI & INTERACTIVE COMMANDS", buf_auto_en.getvalue())

            # Spanish via auto + LANG=es_ES.UTF-8 and ANDROFUS_LANG=es
            buf_es = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "LANG": "es_ES.UTF-8"}, clear=True):
                set_language_setting("auto")
                clear_i18n_cache()
                with redirect_stdout(buf_es):
                    self.assertEqual(cli_main(["help"]), 0)
            out_es = buf_es.getvalue()
            self.assertIn("COMANDOS CLI E INTERACTIVOS", out_es)
            self.assertIn("15 MÓDULOS DE INGENIERÍA USB", out_es)

            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "es"}, clear=False):
                clear_i18n_cache()
                state = TuiState(usb_count=1, bus_usb_count=2, uart_count=0)
                win = _FakeWin(36, 120)
                render_tui(win, state, _ATTRS)
                rendered = win.rendered_text()
                self.assertIn("ISO/IMG/RAW con descompresión auto", rendered)
                self.assertIn("5. Almacenamiento Avanzado", rendered)
                cat5_line = next(ln for ln in rendered.splitlines() if "5. Almacenamiento Avanzado" in ln)
                self.assertIn("(5)", cat5_line)

    def test_ast_completeness_and_placeholder_parity_in_es_catalog(self) -> None:
        es = json.loads(ES_CATALOG_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(es, dict)

        keys: set[str] = set()

        class Visitor(ast.NodeVisitor):
            def visit_Call(self, node: ast.Call) -> None:
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
                if name in {"_", "tr", "ask", "ask_yes_no", "_run_helper", "sec"}:
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        keys.add(node.args[0].value)
                elif name == "cmd" and len(node.args) >= 2:
                    if isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                        keys.add(node.args[1].value)
                elif name == "ToolEntry":
                    for kw in node.keywords:
                        if kw.arg in {"category", "title", "subtitle"} and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            keys.add(kw.value.value)
                    for arg in node.args[1:4]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            keys.add(arg.value)
                elif name == "TuiCategory":
                    for kw in node.keywords:
                        if kw.arg == "title" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            keys.add(kw.value.value)
                    for arg in node.args[2:3]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            keys.add(arg.value)
                elif name == "TuiTool":
                    for idx in (2, 3):
                        if idx < len(node.args) and isinstance(node.args[idx], ast.Constant) and isinstance(node.args[idx].value, str):
                            keys.add(node.args[idx].value)
                    for kw in node.keywords:
                        if kw.arg in {"title", "description"} and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            keys.add(kw.value.value)
                elif name == "ScriptPreset":
                    for idx in (1, 2):
                        if idx < len(node.args) and isinstance(node.args[idx], ast.Constant) and isinstance(node.args[idx].value, str):
                            keys.add(node.args[idx].value)
                    for kw in node.keywords:
                        if kw.arg in {"title", "description"} and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            keys.add(kw.value.value)
                self.generic_visit(node)

        for path in sorted(SRC_ROOT.rglob("*.py")):
            Visitor().visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))

        i18n_mod = ast.parse((SRC_ROOT / "core" / "i18n.py").read_text(encoding="utf-8"))
        for node in ast.walk(i18n_mod):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "LANGUAGE_CHOICES":
                        for elt in node.value.elts:  # type: ignore[union-attr]
                            if isinstance(elt, ast.Tuple) and len(elt.elts) >= 2 and isinstance(elt.elts[1], ast.Constant):
                                keys.add(str(elt.elts[1].value))

        missing = sorted(keys - set(es.keys()))
        self.assertEqual(missing, [], msg=f"Missing es.json keys: {missing[:10]}")

        empty = [k for k, v in es.items() if not isinstance(v, str) or not v.strip()]
        self.assertEqual(empty, [], msg=f"Empty es.json values: {empty[:10]}")

        fmt = string.Formatter()
        mismatched = []
        for k, v in es.items():
            kf = {fn for _, fn, _, _ in fmt.parse(k) if fn is not None}
            vf = {fn for _, fn, _, _ in fmt.parse(v) if fn is not None}
            if kf != vf:
                mismatched.append((k, kf, vf))
        self.assertEqual(mismatched, [], msg=f"Placeholder mismatches: {mismatched[:10]}")


if __name__ == "__main__":
    unittest.main()
