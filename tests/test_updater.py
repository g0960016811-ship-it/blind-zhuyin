"""Unit tests for version comparison, GitHub release checker, zip extraction, and config fields."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import AppConfig
from src.updater import (
    check_for_updates_sync,
    extract_exe_from_zip,
    is_newer_version,
    parse_version,
    select_release_asset,
)


class TestUpdater(unittest.TestCase):
    def test_parse_and_compare_versions(self):
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version("1.10"), (1, 10))
        self.assertTrue(is_newer_version("1.1.0", "1.0.0"))
        self.assertTrue(is_newer_version("v1.10.0", "1.2.9"))
        self.assertFalse(is_newer_version("1.1.0", "1.1.0"))
        self.assertFalse(is_newer_version("1.0.9", "1.1.0"))
        self.assertFalse(is_newer_version("1.1", "1.1.0"))

    def test_select_release_asset_prefers_installer_zip(self):
        assets = [
            {
                "name": "BlindZhuyin.exe",
                "browser_download_url": "https://example.com/BlindZhuyin.exe",
                "size": 100,
            },
            {
                "name": "BlindZhuyin-v1.2.0-Windows.zip",
                "browser_download_url": "https://example.com/plain.zip",
                "size": 200,
            },
            {
                "name": "BlindZhuyin-v1.2.0-Windows-Installer.zip",
                "browser_download_url": "https://example.com/installer.zip",
                "size": 300,
            },
        ]
        url, name, size = select_release_asset(assets)
        self.assertEqual(url, "https://example.com/installer.zip")
        self.assertEqual(name, "BlindZhuyin-v1.2.0-Windows-Installer.zip")
        self.assertEqual(size, 300)

    @patch("src.updater.requests.get")
    def test_check_for_updates_sync_newer(self, mock_get):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "tag_name": "v1.2.0",
            "name": "BlindZhuyin v1.2.0",
            "body": "- 修正選字體驗",
            "html_url": "https://github.com/example/releases/tag/v1.2.0",
            "assets": [
                {
                    "name": "BlindZhuyin-v1.2.0-Windows-Installer.zip",
                    "browser_download_url": "https://example.com/v1.2.0.zip",
                    "size": 12345678,
                }
            ],
        }
        mock_get.return_value = resp

        info, err = check_for_updates_sync(current_version="1.1.0")
        self.assertIsNone(err)
        self.assertIsNotNone(info)
        self.assertEqual(info.version, "1.2.0")
        self.assertEqual(info.download_url, "https://example.com/v1.2.0.zip")
        self.assertIn("修正選字體驗", info.notes)

    @patch("src.updater.requests.get")
    def test_check_for_updates_sync_up_to_date(self, mock_get):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"tag_name": "v1.1.0", "assets": []}
        mock_get.return_value = resp

        info, err = check_for_updates_sync(current_version="1.1.0")
        self.assertIsNone(err)
        self.assertIsNone(info)

    @patch("src.updater.requests.get", side_effect=RuntimeError("offline"))
    def test_check_for_updates_sync_error(self, _mock_get):
        info, err = check_for_updates_sync(current_version="1.1.0")
        self.assertIsNone(info)
        self.assertIsNotNone(err)
        self.assertIn("offline", err)

    def test_extract_exe_from_nested_zip(self):
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "pack.zip"
            dest = Path(td) / "out" / "BlindZhuyin_new.exe"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("BlindZhuyin-v1.2.0/README.md", "hello")
                zf.writestr("BlindZhuyin-v1.2.0/BlindZhuyin.exe", b"MZ" + b"X" * 1024)
            ok = extract_exe_from_zip(zp, dest)
            self.assertTrue(ok)
            self.assertTrue(dest.exists())
            self.assertTrue(dest.read_bytes().startswith(b"MZ"))

    def test_config_update_fields_persist(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = AppConfig(auto_check_updates=False, skipped_update_version="1.2.0")
            cfg.save(p)
            loaded = AppConfig.load(p)
            self.assertFalse(loaded.auto_check_updates)
            self.assertEqual(loaded.skipped_update_version, "1.2.0")


if __name__ == "__main__":
    unittest.main()
