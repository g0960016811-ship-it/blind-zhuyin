"""Unit tests for version comparison, GitHub release checker, zip extraction, and config fields."""

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import AppConfig
from src.updater import (
    UpdateInfo,
    build_apply_update_ps1,
    download_and_stage_update,
    check_for_updates_sync,
    extract_exe_from_zip,
    is_newer_version,
    launch_self_replace_and_restart,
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

    def test_build_apply_update_ps1_unicode_and_no_tasklist(self):
        staged = Path(r"C:\Users\小明\AppData\Local\Temp\BlindZhuyin_update\BlindZhuyin_new.exe")
        target = Path(r"C:\Users\O'Connor\AppData\Local\BlindZhuyin\BlindZhuyin.exe")
        script = build_apply_update_ps1(staged, target, 4321)
        self.assertIn("Wait-Process -Id $TargetPid", script)
        self.assertIn("小明", script)
        self.assertIn("O''Connor", script)
        self.assertNotIn("tasklist", script.lower())
        self.assertNotIn("find /i", script.lower())

    @patch("src.updater.subprocess.Popen")
    @patch("src.updater.sys.platform", "win32")
    def test_launch_self_replace_silent_flags_and_bom(self, mock_popen):
        with tempfile.TemporaryDirectory() as td:
            staged = Path(td) / "BlindZhuyin_new.exe"
            target = Path(td) / "BlindZhuyin.exe"
            staged.write_bytes(b"MZ" + b"0" * 16)
            ok, err = launch_self_replace_and_restart(staged, target, current_pid=9999)
            self.assertTrue(ok, err)
            ps1_path = Path(td) / "apply_update.ps1"
            self.assertTrue(ps1_path.exists())
            self.assertTrue(ps1_path.read_bytes().startswith(b"\xef\xbb\xbf"))

            args, kwargs = mock_popen.call_args
            cmd = args[0]
            self.assertEqual(cmd[0].lower(), "powershell.exe")
            self.assertIn("-WindowStyle", cmd)
            flags = kwargs["creationflags"]
            self.assertEqual(flags, 0x08000000)  # CREATE_NO_WINDOW only
            self.assertEqual(flags & 0x00000008, 0)  # NO DETACHED_PROCESS
            self.assertEqual(kwargs["startupinfo"].wShowWindow, 0)  # SW_HIDE


    def test_guarded_update_asset_is_supported(self):
        result = select_release_asset([{"name": "Windows-Update-v1.3.2.zip", "browser_download_url": "https://example.com/safe", "size": 123}])
        self.assertEqual(result, ("https://example.com/safe", "Windows-Update-v1.3.2.zip", 123))

    def test_manual_recovery_asset_is_not_automatically_downloaded(self):
        result = select_release_asset([{"name": "Windows-Recovery-v1.3.1.zip", "browser_download_url": "https://example.com/recovery"}])
        self.assertEqual(result, ("", "", 0))

    def test_script_retains_backup_and_resets_restart_environment(self):
        text = build_apply_update_ps1(Path("staged.exe"), Path("installed.exe"), 123)
        self.assertIn('[IO.File]::Replace($Pending, $Dst, $Backup)', text)
        self.assertIn('[IO.File]::Replace($Backup, $Dst, $Failed)', text)
        self.assertIn('PYINSTALLER_RESET_ENVIRONMENT', text)
        self.assertIn('New application did not stay running', text)
        self.assertNotIn('Remove-Item -LiteralPath $WorkDir -Recurse', text)

    def test_staged_invalid_hash_and_incomplete_download_are_rejected(self):
        payload = b"MZ" + b"0" * 1_100_000
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {"content-length": str(len(payload))}
        response.iter_content.return_value = [payload]
        with patch("src.updater.requests.get", return_value=response), patch("src.updater.subprocess.run") as launch:
            info = UpdateInfo("1.3.1", "release", "", "", "https://example.com/app.exe", "BlindZhuyin.exe",
                              len(payload), "sha256:" + "0" * 64)
            ok, _, stage = download_and_stage_update(info)
            self.assertFalse(ok)
            self.assertIsNone(stage)
            launch.assert_not_called()
            response.headers = {"content-length": str(len(payload) + 20)}
            ok, _, stage = download_and_stage_update(info)
            self.assertFalse(ok)
            self.assertIsNone(stage)
            launch.assert_not_called()

    @patch("src.updater.sys.platform", "win32")
    def test_failed_launch_preflight_never_stages_a_new_executable(self):
        payload = b"MZ" + b"0" * 1_100_000
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {"content-length": str(len(payload))}
        response.iter_content.return_value = [payload]
        info = UpdateInfo("1.3.1", "release", "", "", "https://example.com/app.exe", "BlindZhuyin.exe",
                          len(payload), "sha256:" + hashlib.sha256(payload).hexdigest())
        with patch("src.updater.requests.get", return_value=response), patch("src.updater.subprocess.run") as launch:
            launch.return_value.returncode = 9
            ok, _, stage = download_and_stage_update(info)
            self.assertFalse(ok)
            self.assertIsNone(stage)
            self.assertEqual(launch.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
            self.assertIn("--self-check", launch.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
