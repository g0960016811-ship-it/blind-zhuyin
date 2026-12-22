import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import build_release_pack as release


class TestReleasePack(unittest.TestCase):
    def test_zip_contains_standalone_install_and_uninstall_batches(self):
        original = release.ROOT
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "installer").mkdir()
            (root / "data").mkdir()
            for name in ("點我一鍵安裝.bat", "點我移除盲打注音.bat", "install.ps1", "uninstall.ps1"):
                (root / "installer" / name).write_bytes((original / "installer" / name).read_bytes())
            for rel in ("README.md", "LICENSE", "data/LICENSE-McBopomofo.txt"):
                (root / rel).write_text("test")
            exe = root / "BlindZhuyin.exe"
            exe.write_bytes(b"MZtest")
            with patch.object(release, "ROOT", root):
                archive = release.package_installer_zip(exe, "1.3.2")
            with zipfile.ZipFile(archive) as zf:
                self.assertEqual(len(zf.namelist()), 6)
                self.assertNotIn("BlindZhuyin-v1.3.2/install.ps1", zf.namelist())
                for name in ("點我一鍵安裝.bat", "點我移除盲打注音.bat"):
                    batch = zf.read(f"BlindZhuyin-v1.3.2/{name}")
                    self.assertIn(b"\r\n# BLINDZHUYIN_POWERSHELL_PAYLOAD\r\n", batch)
                self.assertIn(hashlib.sha256(exe.read_bytes()).hexdigest().encode(), zf.read("BlindZhuyin-v1.3.2/點我一鍵安裝.bat"))
                self.assertIsNone(zf.testzip())
