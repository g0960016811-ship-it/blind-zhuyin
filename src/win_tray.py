"""Pure-ctypes Windows system tray icon (Shell_NotifyIconW) with generated .ico icons."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import struct
import sys
import tempfile
import threading
import zlib
from pathlib import Path
from typing import Callable, Optional, Tuple

# 64-bit safe types
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HWND = ctypes.c_void_p
HICON = ctypes.c_void_p
HCURSOR = ctypes.c_void_p
HBRUSH = ctypes.c_void_p
HMENU = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HANDLE = ctypes.c_void_p
HDEVNOTIFY = ctypes.c_void_p

# Win32 constants
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_DEVICECHANGE = 0x0219
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

DBT_DEVNODES_CHANGED = 0x0007
DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_DEVICEINTERFACE = 0x00000005
DEVICE_NOTIFY_WINDOW_HANDLE = 0x00000000

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_UNCHECKED = 0x00000000
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080

CMD_TOGGLE = 1001
CMD_SETTINGS = 1002
CMD_TEST = 1003
CMD_QUIT = 1004
CMD_LEARNING_BOX = 1005
CMD_CHECK_UPDATE = 1006


def _make_png_rgba(size: int, fill_rgba: Tuple[int, int, int, int], ring_rgba: Tuple[int, int, int, int]) -> bytes:
    """Create a sleek compact PNG icon with generous transparent padding (zero Pillow dep)."""
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    r_outer = size * 0.30
    r_inner = size * 0.23
    raw_rows = bytearray()
    for y in range(size):
        raw_rows.append(0)  # filter type 0
        for x in range(size):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            # Draw a subtle compact white cross-mark inside
            in_bar_h = (abs(y - cy + 1.0) <= 0.85 and abs(x - cx) <= size * 0.11) or (
                abs(y - cy - 2.5) <= 0.85 and abs(x - cx) <= size * 0.09
            )
            in_bar_v = abs(x - cx) <= 0.85 and (cy - 3.5 <= y <= cy + 3.5)
            if d > r_outer:
                raw_rows.extend((0, 0, 0, 0))
            elif d > r_inner:
                raw_rows.extend(ring_rgba)
            elif in_bar_h or in_bar_v:
                raw_rows.extend((255, 255, 255, 255))
            else:
                raw_rows.extend(fill_rgba)

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def write_ico_file(path: Path, active: bool) -> Path:
    """Write a 32x32 PNG-in-ICO file (green when active, slate gray when paused)."""
    if active:
        png = _make_png_rgba(32, (16, 185, 129, 255), (5, 150, 105, 255))
    else:
        png = _make_png_rgba(32, (100, 116, 139, 255), (71, 85, 105, 255))
    header = struct.pack("<HHH", 0, 1, 1)  # reserved, type=icon, count=1
    entry = struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(png), 22)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entry + png)
    return path


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


# {884B96C3-56EF-11D1-BC8C-00A0C91405DD} — Keyboard device interface GUID
GUID_DEVINTERFACE_KEYBOARD = GUID(
    0x884B96C3,
    0x56EF,
    0x11D1,
    (ctypes.c_ubyte * 8)(0xBC, 0x8C, 0x00, 0xA0, 0xC9, 0x14, 0x05, 0xDD),
)


class DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
    _fields_ = [
        ("dbcc_size", wt.DWORD),
        ("dbcc_devicetype", wt.DWORD),
        ("dbcc_reserved", wt.DWORD),
        ("dbcc_classguid", GUID),
        ("dbcc_name", wt.WCHAR * 1),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", HICON),
        ("szTip", wt.WCHAR * 128),
    ]


WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wt.UINT, WPARAM, LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", HICON),
    ]


if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wt.ATOM

    user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        HWND, HMENU, HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = HWND

    user32.DefWindowProcW.argtypes = [HWND, wt.UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT

    user32.DestroyWindow.argtypes = [HWND]
    user32.DestroyWindow.restype = wt.BOOL

    user32.PostMessageW.argtypes = [HWND, wt.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wt.BOOL

    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None

    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = wt.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.restype = wt.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = HMENU

    user32.AppendMenuW.argtypes = [HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    user32.AppendMenuW.restype = wt.BOOL

    user32.TrackPopupMenu.argtypes = [
        HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, ctypes.c_void_p
    ]
    user32.TrackPopupMenu.restype = wt.BOOL

    user32.DestroyMenu.argtypes = [HMENU]
    user32.DestroyMenu.restype = wt.BOOL

    user32.SetForegroundWindow.argtypes = [HWND]
    user32.SetForegroundWindow.restype = wt.BOOL

    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.GetCursorPos.restype = wt.BOOL

    user32.LoadImageW.argtypes = [HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = HANDLE

    user32.RegisterDeviceNotificationW.argtypes = [HWND, ctypes.c_void_p, wt.DWORD]
    user32.RegisterDeviceNotificationW.restype = HDEVNOTIFY

    user32.UnregisterDeviceNotification.argtypes = [HDEVNOTIFY]
    user32.UnregisterDeviceNotification.restype = wt.BOOL

    shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wt.BOOL

    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = HINSTANCE
else:
    user32 = None
    shell32 = None
    kernel32 = None


class SystemTrayIcon:
    """Windows notification area icon running on its own lightweight message-loop thread."""

    def __init__(
        self,
        is_enabled: Callable[[], bool],
        on_toggle: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_open_test: Callable[[], None],
        on_quit: Callable[[], None],
        is_learning_box_visible: Optional[Callable[[], bool]] = None,
        on_toggle_learning_box: Optional[Callable[[], None]] = None,
        on_device_change: Optional[Callable[[], None]] = None,
        on_check_update: Optional[Callable[[], None]] = None,
    ) -> None:
        self._is_enabled = is_enabled
        self._on_toggle = on_toggle
        self._on_open_settings = on_open_settings
        self._on_open_test = on_open_test
        self._on_quit = on_quit
        self._is_learning_box_visible = is_learning_box_visible
        self._on_toggle_learning_box = on_toggle_learning_box
        self._on_device_change = on_device_change
        self._on_check_update = on_check_update

        self._hwnd: Optional[int] = None
        self._dev_notify: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._wndproc_ref: Optional[WNDPROC] = None
        self._icon_on: Optional[int] = None
        self._icon_off: Optional[int] = None
        self._nid: Optional[NOTIFYICONDATAW] = None
        self._tmp_dir = Path(tempfile.gettempdir()) / "BlindZhuyin"

    def _show_menu(self, hwnd: int) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            checked = MF_CHECKED if self._is_enabled() else MF_UNCHECKED
            user32.AppendMenuW(menu, MF_STRING | checked, CMD_TOGGLE, "啟用盲打注音 (右 Shift / Ctrl+Alt+Z)")
            if self._on_toggle_learning_box is not None:
                lb_chk = MF_CHECKED if (self._is_learning_box_visible and self._is_learning_box_visible()) else MF_UNCHECKED
                user32.AppendMenuW(menu, MF_STRING | lb_chk, CMD_LEARNING_BOX, "顯示按鍵學習狀態框")
            user32.AppendMenuW(menu, MF_STRING, CMD_SETTINGS, "設定與習慣分析...")
            user32.AppendMenuW(menu, MF_STRING, CMD_TEST, "開啟即時測試區")
            if self._on_check_update is not None:
                user32.AppendMenuW(menu, MF_STRING, CMD_CHECK_UPDATE, "檢查更新...")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "結束程式")

            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
            cmd = user32.TrackPopupMenu(
                menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, pt.x, pt.y, 0, ctypes.c_void_p(hwnd), None
            )
            if cmd == CMD_TOGGLE:
                self._on_toggle()
            elif cmd == CMD_LEARNING_BOX and self._on_toggle_learning_box is not None:
                self._on_toggle_learning_box()
            elif cmd == CMD_SETTINGS:
                self._on_open_settings()
            elif cmd == CMD_TEST:
                self._on_open_test()
            elif cmd == CMD_CHECK_UPDATE and self._on_check_update is not None:
                self._on_check_update()
            elif cmd == CMD_QUIT:
                self._on_quit()
        finally:
            user32.DestroyMenu(menu)

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TRAYICON:
            ev = lparam & 0xFFFF
            if ev == WM_LBUTTONUP:
                self._on_toggle()
                return 0
            if ev == WM_LBUTTONDBLCLK:
                self._on_open_settings()
                return 0
            if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_menu(hwnd)
                return 0
        elif msg == WM_DEVICECHANGE:
            if (
                wparam in (DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE, DBT_DEVNODES_CHANGED)
                and self._on_device_change is not None
            ):
                try:
                    self._on_device_change()
                except Exception:
                    pass
            return 1
        elif msg == WM_DESTROY:
            if self._dev_notify:
                user32.UnregisterDeviceNotification(self._dev_notify)
                self._dev_notify = None
            if self._nid:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def update_state(self, active: bool) -> None:
        if shell32 is None or self._nid is None or self._hwnd is None:
            return
        self._nid.hIcon = self._icon_on if active else self._icon_off
        self._nid.szTip = (
            "BlindZhuyin 盲打注音容錯（啟用中）" if active else "BlindZhuyin 盲打注音容錯（已暫停）"
        )
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))

    def start(self) -> None:
        if user32 is None:
            return
        ready = threading.Event()

        def _run() -> None:
            ico_on_path = write_ico_file(self._tmp_dir / "tray_on_v2.ico", True)
            ico_off_path = write_ico_file(self._tmp_dir / "tray_off_v2.ico", False)
            self._icon_on = user32.LoadImageW(None, str(ico_on_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            self._icon_off = user32.LoadImageW(None, str(ico_off_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)

            hinst = kernel32.GetModuleHandleW(None)
            cls_name = "BlindZhuyinTrayClass"
            self._wndproc_ref = WNDPROC(self._wndproc)
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))

            self._hwnd = user32.CreateWindowExW(
                0, cls_name, "BlindZhuyinTray", 0, 0, 0, 0, 0, None, None, hinst, None
            )
            if not self._hwnd:
                ready.set()
                return

            active = self._is_enabled()
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAYICON
            nid.hIcon = self._icon_on if active else self._icon_off
            nid.szTip = (
                "BlindZhuyin 盲打注音容錯（啟用中）" if active else "BlindZhuyin 盲打注音容錯（已暫停）"
            )
            self._nid = nid
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

            # Register zero-CPU OS notification for keyboard plug/unplug events
            if self._on_device_change is not None:
                flt = DEV_BROADCAST_DEVICEINTERFACE_W()
                flt.dbcc_size = ctypes.sizeof(DEV_BROADCAST_DEVICEINTERFACE_W)
                flt.dbcc_devicetype = DBT_DEVTYP_DEVICEINTERFACE
                flt.dbcc_classguid = GUID_DEVINTERFACE_KEYBOARD
                self._dev_notify = user32.RegisterDeviceNotificationW(
                    self._hwnd, ctypes.byref(flt), DEVICE_NOTIFY_WINDOW_HANDLE
                )
            ready.set()

            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

        self._thread = threading.Thread(target=_run, name="BlindZhuyin-Tray", daemon=True)
        self._thread.start()
        ready.wait(timeout=2.0)

    def stop(self) -> None:
        if user32 is not None and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
