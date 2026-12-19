"""Unit tests verifying 64-bit Windows ctypes structures and icon generation."""

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path

from src.config import AppConfig
from src.win_hook import (
    EXTRA_INFO_MAGIC,
    GUITHREADINFO,
    INPUT,
    KBDLLHOOKSTRUCT,
    acquire_single_instance_mutex,
    release_mutex,
)
from src.win_tray import (
    DEV_BROADCAST_DEVICEINTERFACE_W,
    GUID_DEVINTERFACE_KEYBOARD,
    _make_png_rgba,
    write_ico_file,
)


class TestWinStructs(unittest.TestCase):
    def test_input_struct_size_64bit(self):
        if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(INPUT), 40)
            self.assertEqual(ctypes.sizeof(KBDLLHOOKSTRUCT), 24)
            self.assertGreaterEqual(ctypes.sizeof(GUITHREADINFO), 72)

    def test_extra_info_magic_nonzero(self):
        self.assertNotEqual(EXTRA_INFO_MAGIC, 0)

    def test_ico_generation(self):
        with tempfile.TemporaryDirectory() as td:
            p_on = write_ico_file(Path(td) / "on.ico", True)
            p_off = write_ico_file(Path(td) / "off.ico", False)
            self.assertTrue(p_on.exists() and p_on.stat().st_size > 100)
            self.assertTrue(p_off.exists() and p_off.stat().st_size > 100)
            # ICO header bytes: 00 00 01 00 01 00
            self.assertEqual(p_on.read_bytes()[:6], b"\x00\x00\x01\x00\x01\x00")

    def test_right_shift_tap_default_enabled(self):
        cfg = AppConfig()
        self.assertTrue(cfg.right_shift_tap)

    def test_single_instance_mutex(self):
        if sys.platform != "win32":
            return
        name = "Local\\BlindZhuyinUnitTestMutex_5135"
        h1, first1 = acquire_single_instance_mutex(name)
        try:
            self.assertTrue(first1)
            self.assertIsNotNone(h1)
            h2, first2 = acquire_single_instance_mutex(name)
            self.assertFalse(first2)
            self.assertIsNone(h2)
        finally:
            release_mutex(h1)

    def test_compact_tray_icon_padding(self):
        import struct
        import zlib

        png = _make_png_rgba(32, (16, 185, 129, 255), (5, 150, 105, 255))
        # Find IDAT payload
        pos = 8
        idat = b""
        while pos < len(png):
            length = struct.unpack(">I", png[pos : pos + 4])[0]
            ctype = png[pos + 4 : pos + 8]
            chunk_data = png[pos + 8 : pos + 8 + length]
            if ctype == b"IDAT":
                idat += chunk_data
            pos += 12 + length
        raw = zlib.decompress(idat)
        stride = 1 + 32 * 4

        def alpha_at(x, y):
            return raw[y * stride + 1 + x * 4 + 3]

        # Generous transparent border (smaller circle)
        self.assertEqual(alpha_at(0, 0), 0)
        self.assertEqual(alpha_at(3, 3), 0)
        self.assertEqual(alpha_at(4, 16), 0)
        # Center is opaque
        self.assertEqual(alpha_at(16, 16), 255)

    def test_dev_broadcast_struct_and_guid(self):
        import ctypes

        self.assertEqual(GUID_DEVINTERFACE_KEYBOARD.Data1, 0x884B96C3)
        self.assertEqual(GUID_DEVINTERFACE_KEYBOARD.Data2, 0x56EF)
        self.assertEqual(GUID_DEVINTERFACE_KEYBOARD.Data3, 0x11D1)
        self.assertGreaterEqual(ctypes.sizeof(DEV_BROADCAST_DEVICEINTERFACE_W), 32)

    def test_query_windows_ime_safe(self):
        from src.win_hook import query_windows_ime_is_chinese

        res = query_windows_ime_is_chinese()
        self.assertIn(res, (True, False, None))


if __name__ == "__main__":
    unittest.main()
