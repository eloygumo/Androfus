"""Tests for the full-screen cfdisk-style sober Graphite & Emerald curses TUI."""

from __future__ import annotations

import curses
import os
import tempfile
import unittest
from unittest.mock import patch

from androfus.core.config import set_app_name
from androfus.main import main as cli_main
from androfus.tui import (
    TUI_CATEGORIES,
    TuiState,
    handle_key,
    render_tui,
    run_inline_tool,
    strip_ansi,
)


class FakeCursesWin:
    """Strict mock of a curses window enforcing terminal dimensions and bottom-right guard."""

    def __init__(self, height: int, width: int) -> None:
        self.height = height
        self.width = width
        self.grid: list[list[str]] = [[" " for _ in range(width)] for _ in range(height)]
        self.refreshed = False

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
        self.refreshed = True

    def rendered_text(self) -> str:
        return "\n".join("".join(row) for row in self.grid)


DUMMY_ATTRS = {
    "accent": 0,
    "green": 0,
    "border": 0,
    "border_focus": 0,
    "highlight": 0,
    "bar": 0,
    "text": 0,
    "dim": 0,
    "muted_badge": 0,
    "warn": 0,
}


class TuiTestCase(unittest.TestCase):
    def test_strip_ansi(self) -> None:
        raw = "\x1b[1;32mHello\x1b[0m \x1b[92mWorld\x1b[0m"
        self.assertEqual(strip_ansi(raw), "Hello World")

    def test_render_tui_large_compact_and_tiny_and_custom_app_name(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False
        ):
            state = TuiState(usb_count=1, bus_usb_count=4, uart_count=2)

            win_lg = FakeCursesWin(36, 120)
            render_tui(win_lg, state, DUMMY_ATTRS)
            txt_lg = win_lg.rendered_text()
            self.assertTrue(win_lg.refreshed)
            self.assertIn("ANDROFUS v", txt_lg)
            self.assertIn("[USBs: 1]  [Bus: 4]  [UART: 2]", txt_lg)
            self.assertIn("CATEGORIES [1-6]", txt_lg)
            self.assertIn("▄██████████████▄", txt_lg)
            self.assertIn("[↑/↓] Move", txt_lg)

            # Custom app name appears in TUI header
            set_app_name("MyUsbLab")
            render_tui(win_lg, state, DUMMY_ATTRS)
            self.assertIn("MYUSBLAB v", win_lg.rendered_text())

            win_md = FakeCursesWin(24, 80)
            render_tui(win_md, state, DUMMY_ATTRS)
            self.assertIn("MYUSBLAB v", win_md.rendered_text())

            win_sm = FakeCursesWin(12, 40)
            render_tui(win_sm, state, DUMMY_ATTRS)
            self.assertIn("Terminal too small", win_sm.rendered_text())

    def test_navigation_shortcuts_help_and_inline_execution(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False
        ):
            state = TuiState()
            self.assertEqual(state.focus, "tools")

            # Category shortcut '6' -> UART, DevTools & Gestión
            handle_key(state, ord("6"))
            self.assertEqual(state.active_category.id, "devmgmt")
            self.assertEqual(state.tool_idx, 0)

            # Navigate down to Self-Test (index 3 -> tool_key '4')
            for _ in range(3):
                handle_key(state, curses.KEY_DOWN)
            self.assertEqual(state.active_tool.tool_key, "4")
            self.assertTrue(state.active_tool.inline)

            # Trigger inline run
            action = handle_key(state, 10)
            self.assertEqual(action, "run_tool")
            run_inline_tool(state, state.active_tool)
            self.assertIn("System Self-Test", state.output_title)
            self.assertTrue(any("lsblk" in ln for ln in state.output_lines))

            # Scroll output & switch focus with Tab/Left/Right
            handle_key(state, curses.KEY_NPAGE)
            handle_key(state, curses.KEY_PPAGE)
            handle_key(state, 9)  # tools -> output
            self.assertEqual(state.focus, "output")
            handle_key(state, curses.KEY_LEFT)
            self.assertEqual(state.focus, "tools")

            # Help overlay toggle & dismiss
            handle_key(state, ord("h"))
            self.assertTrue(state.show_help_overlay)
            win = FakeCursesWin(30, 100)
            render_tui(win, state, DUMMY_ATTRS)
            self.assertIn("ANDROFUS — SHORTCUTS", win.rendered_text())
            handle_key(state, ord(" "))
            self.assertFalse(state.show_help_overlay)

            # GUI shortcut & quit shortcut
            handle_key(state, ord("g"))
            self.assertTrue(state.launch_gui)
            self.assertTrue(state.should_exit)

            state2 = TuiState()
            handle_key(state2, ord("q"))
            self.assertTrue(state2.should_exit)
            self.assertFalse(state2.launch_gui)

    def test_main_dispatch_and_no_vm_nfc_categories(self) -> None:
        with patch("androfus.main.run_interactive_menu", return_value=0) as mock_plain:
            rc = cli_main(["--plain-menu"])
            self.assertEqual(rc, 0)
            mock_plain.assert_called_once()

        with (
            patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("androfus.tui.run_fullscreen_tui", return_value=0) as mock_tui,
        ):
            rc2 = cli_main(["--menu"])
            self.assertEqual(rc2, 0)
            mock_tui.assert_called_once()

        self.assertEqual(len(TUI_CATEGORIES), 6)
        all_titles = " ".join(
            f"{cat.title} " + " ".join(f"{t.title} {t.description}" for t in cat.tools)
            for cat in TUI_CATEGORIES
        ).lower()
        for forbidden in ("qemu", "androbox", "virtual machine", "nfc", "ndef"):
            self.assertNotIn(forbidden, all_titles)


if __name__ == "__main__":
    unittest.main()
