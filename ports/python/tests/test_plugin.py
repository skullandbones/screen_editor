"""
Unit tests for Python SE Editor dynamic shared object (.so) plugin subsystem.
Conforms to Rule 4 (.so mandate), Rule 9 output standards, and <= 80 chars.
"""

import os
import unittest
from se.editor import Editor
from se.plugin import PluginManager, HostAPI

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)
PLUGINS_DIR = os.path.join(REPO_ROOT, "plugins")


class TestPluginSubsystem(unittest.TestCase):
    """Test suite validating PluginManager and loadable .so plugins."""

    def setUp(self):
        self.editor = Editor()
        self.manager = PluginManager(self.editor)
        self.manager.search_path = f"{PLUGINS_DIR}:plugins:./plugins:."
        for slot_id in range(len(self.manager.slots)):
            self.manager.unload_slot(slot_id)
        for slot_id, name in enumerate(
            ("rot13.so", "wordcnt.so", "beautify.so")
        ):
            so_path = self.manager.resolve_so_path(name)
            self.assertIsNotNone(
                so_path, f"Missing compiled shared plugin: {name}"
            )
            self.assertTrue(
                self.manager.load_so_into_slot(slot_id, so_path),
                f"Failed to load {so_path} into slot {slot_id}",
            )
        self.api = HostAPI(self.editor)

    def test_01_plugin_discovery(self):
        """Step 1: Discover dynamically loaded .so plugins in slots."""
        print("[*] Step 1: Discovering loaded .so plugins...", flush=True)
        plugins = dict(self.manager.list_plugins())
        self.assertIn("ROT13", plugins)
        self.assertIn("WORDCNT", plugins)
        self.assertIn("BEAUTIFY", plugins)
        for slot_id in range(3):
            slot = self.manager.slots[slot_id]
            self.assertTrue(slot.active)
            self.assertFalse(slot.is_builtin)
            self.assertTrue(slot.so_path.endswith(".so"))
        print("[+] Step 1: Loaded .so plugins discovered.", flush=True)

    def test_02_rot13_line_and_block(self):
        """Step 2: Test ROT13 .so execution on line and block selection."""
        print("[*] Step 2: Testing ROT13 transformation...", flush=True)
        # Line transformation
        self.editor.buffer.set_line(0, "Hello World")
        self.editor.buffer.cursor_row = 0
        self.editor.buffer.cursor_col = 0
        self.editor.buffer.block_active = 0

        ok = self.manager.execute("ROT13")
        self.assertTrue(ok)
        self.assertEqual(self.editor.buffer.get_line(0), "Uryyb Jbeyq")

        # Second ROT13 restores original text
        ok = self.manager.execute("ROT13")
        self.assertTrue(ok)
        self.assertEqual(self.editor.buffer.get_line(0), "Hello World")

        # Block transformation
        self.editor.buffer.set_line(0, "ABCDEFGHIJ")
        self.editor.buffer.block_active = 2
        self.editor.buffer.block_start_row = 0
        self.editor.buffer.block_start_col = 3
        self.editor.buffer.block_end_row = 0
        self.editor.buffer.block_end_col = 7

        ok = self.manager.execute("ROT13")
        self.assertTrue(ok)
        self.assertEqual(self.editor.buffer.get_line(0), "NOPQRSTUVW")
        print("[+] Step 2: ROT13 transformations verified.", flush=True)

    def test_03_wordcnt_execution(self):
        """Step 3: Test WORDCNT .so execution on document."""
        print("[*] Step 3: Testing WORDCNT plugin execution...", flush=True)
        self.editor.buffer.lines = [
            "The quick brown fox",
            "jumps over the lazy dog",
        ]
        self.editor.buffer.block_active = 0
        modal_captures = []
        self.editor.modal.show_alert_50x7 = (
            lambda title, m1, m2: modal_captures.append((title, m1, m2))
        )
        ok = self.manager.execute("WORDCNT")
        self.assertTrue(ok)
        self.assertEqual(len(modal_captures), 1)
        title, m1, m2 = modal_captures[0]
        self.assertEqual(title, "Word Count")
        self.assertIn("Lines: 2", m1)
        self.assertIn("Words: 9", m1)
        self.assertIn("Characters: 42", m2)
        print("[+] Step 3: WORDCNT plugin execution verified.", flush=True)

    def test_04_beautify_formatting(self):
        """Step 4: Test BEAUTIFY .so plugin Z80 assembly alignment."""
        print("[*] Step 4: Testing BEAUTIFY formatting...", flush=True)
        # Single-line formatting via beautify.so
        self.editor.buffer.lines = ["start: ld a, 10 ; init count"]
        self.editor.buffer.cursor_row = 0
        self.editor.buffer.cursor_col = 0
        self.editor.buffer.block_active = 0
        ok = self.manager.execute("BEAUTIFY")
        self.assertTrue(ok)
        formatted = self.editor.buffer.get_line(0)
        self.assertTrue(formatted.startswith("start:"))
        self.assertIn("LD", formatted)
        self.assertIn("; init count", formatted)

        # Full document beautify
        self.editor.buffer.lines = [
            "loop: djnz loop ; loop back",
            "ret",
        ]
        self.editor.buffer.block_active = 0
        ok = self.manager.execute("BEAUTIFY")
        self.assertTrue(ok)
        self.assertTrue(self.editor.buffer.get_line(0).startswith("loop:"))
        self.assertIn("DJNZ", self.editor.buffer.get_line(0))
        print("[+] Step 4: BEAUTIFY formatting verified.", flush=True)

    def test_05_host_api_primitives(self):
        """Step 5: Test HostAPI getter and setter primitives."""
        print("[*] Step 5: Testing HostAPI primitives...", flush=True)
        self.api.commit_line(0, "Test Host API")
        self.assertEqual(self.api.checkout_line(0), "Test Host API")
        self.assertEqual(self.api.get_total_lines(), 1)

        self.api.set_cursor(0, 5)
        self.assertEqual(self.api.get_cursor(), (0, 5))

        self.api.set_status_msg("Plugin Status")
        self.assertEqual(self.editor.status_msg, "Plugin Status")
        print("[+] Step 5: HostAPI primitives verified.", flush=True)


if __name__ == "__main__":
    unittest.main()
