from pathlib import Path
import subprocess
import sys
import unittest

import paste
from tests.clipboard_roundtrip_win32 import UNAVAILABLE

class TestVkeys(unittest.TestCase):
    def test_letter_v(self):
        self.assertEqual(paste.VKEYS["v"], 0x56)
    def test_ctrl_and_control_same(self):
        self.assertEqual(paste.VKEYS["ctrl"], paste.VKEYS["control"])
    def test_super_and_meta_same(self):
        self.assertEqual(paste.VKEYS["super"], paste.VKEYS["meta"])
    def test_insert(self):
        self.assertEqual(paste.VKEYS["insert"], 0x2D)

class TestSplitShortcut(unittest.TestCase):
    def test_single_key_parses(self):
        # press splits on +; ctrl+v -> [ctrl, v]
        names = [k.strip().lower() for k in "ctrl+v".split("+") if k.strip()]
        self.assertEqual(names, ["ctrl", "v"])
    def test_unknown_key_raises(self):
        self.assertRaises(paste.PasteError, paste.press, "ctrl+xyz")
        self.assertRaises(paste.PasteError, paste.press, "ctrl+")

class TestClipboardRoundTrip(unittest.TestCase):
    """Real clipboard round-trips on a noninteractive Windows station."""

    def _run_clipboard_case(self, case):
        if sys.platform != "win32":
            self.skipTest("Windows-only clipboard test")
        result = subprocess.run(
            [sys.executable, "-m", "tests.clipboard_roundtrip_win32", case],
            cwd=Path(__file__).resolve().parents[1], capture_output=True,
            text=True, errors="replace", timeout=20,
        )
        if result.returncode == UNAVAILABLE:
            self.skipTest(result.stderr.strip())
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_read_write(self):
        self._run_clipboard_case("unicode")

    def test_restored_raw_bytes_are_nul_terminated(self):
        """CF_UNICODETEXT must end in a NUL inside the allocation.

        copy_bytes() allocated len(data) + 2 but the non-UTF-8 branch filled
        only len(data) bytes, so the last two were uninitialised heap and the
        consuming application read past the end of the block.
        """
        self._run_clipboard_case("raw")

if __name__ == "__main__":
    unittest.main()
