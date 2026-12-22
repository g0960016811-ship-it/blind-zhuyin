# Windows integration checks for the updater and manual installer. All fixtures are isolated.
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))
from src.updater import build_apply_update_ps1
from scripts.build_release_pack import build_embedded_batch

FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def run_ps(path, timeout=65, env=None):
    return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(path)],
                          creationflags=FLAGS, capture_output=True, timeout=timeout, env=env)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    with tempfile.TemporaryDirectory(prefix='BlindZhuyin_integration_') as temp:
        root = Path(temp)
        compile_script = root / 'compile.ps1'
        csharp = '''using System; using System.IO; using System.Threading; using System.Reflection;
        public class __CLASS__ { public static int Main(string[] args) {
            if (args.Length > 0 && args[0] == "--self-check") return __CHECK__;
            var path = Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), "probe.log");
            File.AppendAllText(path, "__TAG__|" + Environment.GetEnvironmentVariable("PYINSTALLER_RESET_ENVIRONMENT") + Environment.NewLine);
            Thread.Sleep(__SLEEP__); return 0; } }'''
        lines = []
        for tag, duration, check in [('old', 18000, 0), ('new', 18000, 0), ('bad', 1, 0), ('invalid', 1, 7)]:
            code = csharp.replace('__CLASS__', 'Probe' + tag).replace('__TAG__', tag).replace('__SLEEP__', str(duration)).replace('__CHECK__',str(check))
            path = root / f'{tag}.exe'
            lines.append(f"Add-Type -TypeDefinition @'\n{code}\n'@ -OutputAssembly '{path}' -OutputType WindowsApplication -ErrorAction Stop")
        compile_script.write_text('\n'.join(lines), encoding='utf-8-sig')
        result = run_ps(compile_script)
        assert result.returncode == 0, result.stderr.decode(errors='replace')

        def case(name, staged_kind, locked=False, missing=False):
            install = root / (name + ' 中文 O\'Connor')
            install.mkdir()
            target = install / f'Probe{name}.exe'
            shutil.copy2(root / 'old.exe', target)
            original = digest(target)
            # Actual updater uses a unique staging folder in the user's temp directory.
            stage = Path(tempfile.mkdtemp(prefix='BlindZhuyin_update_'))
            staged = stage / '新版本.exe'
            if not missing:
                shutil.copy2(root / f'{staged_kind}.exe', staged)
            old = None
            try:
                if locked:
                    old = subprocess.Popen([str(target)], creationflags=FLAGS)
                    time.sleep(0.4)
                pid = old.pid if old else 2147483000
                script = build_apply_update_ps1(staged, target, pid)
                # Suppress only the user-facing failure dialog during automated tests.
                script = script.replace("    Show-UpdateFailure '更新未成功。程式已嘗試恢復舊版；如仍無法啟動，請至 GitHub 下載完整安裝包，直接覆蓋安裝。個人學習資料未被刪除。'", "    Write-UpdateLog 'Failure notification would be displayed.'")
                if locked:
                    # Exercise the actual wait/lock failure branch with a shorter test deadline.
                    script = script.replace('-Timeout 15', '-Timeout 1').replace('$i -lt 60', '$i -lt 3').replace('$i -eq 59', '$i -eq 2')
                script_file = stage / 'apply_update.ps1'
                script_file.write_text(script, encoding='utf-8-sig')
                result = run_ps(script_file)
                log = (install / 'update.log').read_text(encoding='utf-8-sig')
                marker = install / 'probe.log'
                marks = marker.read_text() if marker.exists() else ''
                if name == 'success':
                    assert result.returncode == 0, (result.returncode, log, result.stderr)
                    assert digest(target) == digest(root / 'new.exe'), log
                    assert digest(Path(str(target) + '.previous.bak')) == original, log
                    assert 'new|1' in marks and not stage.exists(), (marks, stage.exists(), log)
                else:
                    assert result.returncode != 0, log
                    assert digest(target) == original, log
                    if not locked:
                        assert 'old|1' in marks, (marks, log)
                    else:
                        assert old.poll() is None, log
                    if name == 'rollback':
                        assert 'bad|1' in marks and 'Previous executable restored.' in log, (marks, log)
                print(name, 'PASSED', flush=True)
            finally:
                if old and old.poll() is None:
                    old.terminate()
                    old.wait(timeout=5)
                # Stop only our fixtures by matching their exact paths. No real app is touched.
                cleanup = root / f'cleanup-{name}.ps1'
                target_ps = "'" + str(target).replace("'", "''") + "'"
                cleanup.write_text(f"Get-Process -Name '{target.stem}' -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -eq {target_ps} }} | Stop-Process -Force -ErrorAction SilentlyContinue", encoding='utf-8-sig')
                run_ps(cleanup, timeout=10)
                if stage.exists():
                    for path in stage.iterdir():
                        if path.is_file():
                            path.unlink()
                    stage.rmdir()

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(case, 'success', 'new'), executor.submit(case, 'rollback', 'bad'),
                       executor.submit(case, 'missing', 'new', False, True), executor.submit(case, 'locked', 'new', True)]
            for future in futures:
                future.result()

        def installer_case(name, staged_kind, prior=True):
            work = root / ('installer_' + name + " 中文 O'Connor")
            work.mkdir()
            package = work / 'package'; package.mkdir()
            desktop = work / 'desktop'; desktop.mkdir()
            appdata = work / 'appdata'; appdata.mkdir()
            personal = appdata / 'BlindZhuyin'; personal.mkdir()
            (personal / 'config.json').write_text('preserve-me')
            local = work / 'local'; local.mkdir()
            tempdir = work / 'temp'; tempdir.mkdir()
            install = local / 'BlindZhuyin'
            install.mkdir()
            target = install / 'BlindZhuyin.exe'
            if prior:
                shutil.copy2(root / 'old.exe', target)
                (install / 'BlindZhuyin.exe.previous.bak').write_bytes(b'old backup')
                (install / 'apply_update.ps1').write_text('obsolete')
            shutil.copy2(root / f'{staged_kind}.exe', package / 'BlindZhuyin.exe')
            Path(str(package / 'BlindZhuyin.exe') + ':Zone.Identifier').write_text('[ZoneTransfer]\nZoneId=3\n')
            source = (PROJECT_DIR / "installer" / "install.ps1").read_text(encoding='utf-8-sig')
            # Redirect only the desktop shortcut and pause prompt to keep real user files untouched.
            desktop_ps = "'" + str(desktop).replace("'", "''") + "'"
            source = source.replace("[Environment]::GetFolderPath('Desktop')", desktop_ps)
            source = '\n'.join(line for line in source.splitlines() if not line.strip().startswith('Read-Host '))
            batch = package / '點我一鍵安裝.bat'
            expected_hash = digest(package / 'BlindZhuyin.exe') if staged_kind != 'invalid' else '0' * 64
            batch.write_bytes(build_embedded_batch(PROJECT_DIR / 'installer' / '點我一鍵安裝.bat', source, expected_hash))
            assert not (package / 'install.ps1').exists()
            env = {**os.environ, 'LOCALAPPDATA': str(local), 'APPDATA': str(appdata), 'TEMP': str(tempdir), 'TMP': str(tempdir)}
            try:
                result = subprocess.run(f'cmd.exe /d /s /c ""{batch}""', creationflags=FLAGS,
                                        capture_output=True, input=b"\r\n", timeout=75, env=env)
                if staged_kind == 'new':
                    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
                    assert digest(target) == digest(root / 'new.exe')
                    try:
                        Path(str(target) + ':Zone.Identifier').read_text()
                    except FileNotFoundError:
                        pass
                    else:
                        raise AssertionError('Verified installed EXE still has the download marker')
                    assert (desktop / '盲打注音 BlindZhuyin.lnk').exists()
                    assert (appdata / 'Microsoft/Windows/Start Menu/Programs/Startup/BlindZhuyin.lnk').exists()
                    assert not list(install.glob('BlindZhuyin.exe*.bak')), list(install.iterdir())
                    assert not (install / 'apply_update.ps1').exists()
                    assert (personal / 'config.json').read_text() == 'preserve-me'
                else:
                    assert result.returncode != 0, (result.returncode, result.stdout, result.stderr)
                    assert digest(target) == digest(root / 'old.exe'), result.stdout
                    assert (personal / 'config.json').read_text() == 'preserve-me'
                print('installer', name, 'PASSED', flush=True)
            finally:
                cleanup = work / 'cleanup.ps1'
                target_ps = "'" + str(target).replace("'", "''") + "'"
                cleanup.write_text(f"Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -eq {target_ps} }} | Stop-Process -Force -ErrorAction SilentlyContinue", encoding='utf-8-sig')
                run_ps(cleanup, timeout=10)

        # The real installer closes every previous BlindZhuyin instance, so install cases run sequentially.
        installer_case('fresh', 'new', False)
        installer_case('upgrade', 'new')
        installer_case('rollback', 'bad')
        installer_case('invalid', 'invalid')
    print('All eight Windows updater and installer integration scenarios passed.')


if __name__ == '__main__':
    main()
