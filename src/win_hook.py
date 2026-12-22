"""Windows 64-bit low-level keyboard hook, Unicode text injector, and caret locator."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import queue
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

# 64-bit safe Win32 scalar / handle types
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HWND = ctypes.c_void_p
HHOOK = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HGLOBAL = ctypes.c_void_p

# Hook & message constants
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10
LLKHF_LOWER_IL_INJECTED = 0x02

# SendInput constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

# Virtual keys
VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_ESCAPE = 0x1B
VK_CAPITAL = 0x14
VK_SPACE = 0x20

# Native Windows IME status constants
WM_IME_CONTROL = 0x0283
IMC_GETCONVERSIONMODE = 0x0001
IMC_GETOPENSTATUS = 0x0005
IME_CMODE_NATIVE = 0x0001
SMTO_ABORTIFHUNG = 0x0002
LANG_ZH_TW = 0x0404
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_V = 0x56
VK_Z = 0x5A
VK_A = 0x41
VK_PRIOR = 0x21     # PageUp
VK_NEXT = 0x22      # PageDown
VK_OEM_PLUS = 0xBB  # '='
VK_OEM_4 = 0xDB     # '['
VK_OEM_5 = 0xDC     # '\'
VK_OEM_6 = 0xDD     # ']'
VK_OEM_7 = 0xDE     # "'"

# DWM constants for Windows 11 rounded corners & subtle border
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2

# Window extended styles for non-focus-stealing overlay
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)

# Clipboard constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

# Magic tag to guarantee we never self-intercept our own injected keystrokes
EXTRA_INFO_MAGIC = 0x425A5949  # "BZYI"

# US QWERTY virtual-key -> DaChen unshifted key char
VK_TO_CHAR_UNSHIFTED = {
    0x31: "1",
    0x32: "2",
    0x33: "3",
    0x34: "4",
    0x35: "5",
    0x36: "6",
    0x37: "7",
    0x38: "8",
    0x39: "9",
    0x30: "0",
    0xBD: "-",  # VK_OEM_MINUS
    0xBA: ";",  # VK_OEM_1
    0xBC: ",",  # VK_OEM_COMMA
    0xBE: ".",  # VK_OEM_PERIOD
    0xBF: "/",  # VK_OEM_2
    0xDE: "'",  # VK_OEM_7
    0xDB: "[",  # VK_OEM_4
    0xDD: "]",  # VK_OEM_6
    0x20: " ",  # VK_SPACE
    **{ord(c.upper()): c for c in "abcdefghijklmnopqrstuvwxyz"},
}

VK_TO_CHAR_SHIFTED = {
    0x31: "!",
    0x39: "(",
    0x30: ")",
    0xBA: ":",
    0xBC: "<",
    0xBE: ">",
    0xBF: "?",
    0xDE: '"',
}


# ---------------- Structures (64-bit exact sizes) ---------------- #

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wt.DWORD),
        ("u", _INPUT_UNION),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", HWND),
        ("hwndFocus", HWND),
        ("hwndCapture", HWND),
        ("hwndMenuOwner", HWND),
        ("hwndMoveSize", HWND),
        ("hwndCaret", HWND),
        ("rcCaret", wt.RECT),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


# ---------------- Win32 API Binding ---------------- #

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = HHOOK

    user32.UnhookWindowsHookEx.argtypes = [HHOOK]
    user32.UnhookWindowsHookEx.restype = wt.BOOL

    user32.CallNextHookEx.argtypes = [HHOOK, ctypes.c_int, WPARAM, LPARAM]
    user32.CallNextHookEx.restype = LRESULT

    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = wt.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.restype = wt.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, WPARAM, LPARAM]
    user32.PostThreadMessageW.restype = wt.BOOL

    user32.GetKeyState.argtypes = [ctypes.c_int]
    user32.GetKeyState.restype = ctypes.c_short

    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wt.UINT

    user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
    user32.GetGUIThreadInfo.restype = wt.BOOL

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = HWND

    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD

    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wt.RECT)]
    user32.GetWindowRect.restype = wt.BOOL

    user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(wt.POINT)]
    user32.ClientToScreen.restype = wt.BOOL

    user32.GetWindowLongPtrW.argtypes = [HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t

    user32.SetWindowLongPtrW.argtypes = [HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t

    user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.SetWindowPos.restype = wt.BOOL

    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int

    user32.GetParent.argtypes = [HWND]
    user32.GetParent.restype = HWND

    user32.OpenClipboard.argtypes = [HWND]
    user32.OpenClipboard.restype = wt.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wt.BOOL
    user32.SetClipboardData.argtypes = [wt.UINT, HGLOBAL]
    user32.SetClipboardData.restype = HGLOBAL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wt.BOOL

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wt.DWORD
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = HINSTANCE
    kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = HGLOBAL
    kernel32.GlobalLock.argtypes = [HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [HGLOBAL]
    kernel32.GlobalUnlock.restype = wt.BOOL

    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wt.BOOL

    user32.MessageBoxW.argtypes = [HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
    user32.MessageBoxW.restype = ctypes.c_int

    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    except Exception:
        dwmapi = None

    try:
        imm32 = ctypes.WinDLL("imm32")
        imm32.ImmGetDefaultIMEWnd.argtypes = [HWND]
        imm32.ImmGetDefaultIMEWnd.restype = HWND
    except Exception:
        imm32 = None

    user32.GetKeyboardLayout.argtypes = [wt.DWORD]
    user32.GetKeyboardLayout.restype = ctypes.c_void_p

    user32.SendMessageTimeoutW.argtypes = [
        HWND, wt.UINT, WPARAM, LPARAM, wt.UINT, wt.UINT, ctypes.POINTER(LRESULT)
    ]
    user32.SendMessageTimeoutW.restype = LRESULT
else:
    user32 = None
    kernel32 = None
    dwmapi = None
    imm32 = None


ERROR_ALREADY_EXISTS = 183


def acquire_single_instance_mutex(name: str = "Local\\BlindZhuyinSingleInstance") -> Tuple[Optional[int], bool]:
    """Acquire a named Win32 mutex. Returns (handle, is_first_instance)."""
    if kernel32 is None:
        return None, True
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not handle:
        return None, True
    if err == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None, False
    return int(handle), True


def release_mutex(handle: Optional[int]) -> None:
    if kernel32 is not None and handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def show_info_box(title: str, message: str) -> None:
    if user32 is not None:
        user32.MessageBoxW(None, message, title, 0x00000040)  # MB_ICONINFORMATION


def _is_down(vk: int) -> bool:
    if user32 is None:
        return False
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def get_modifiers() -> Tuple[bool, bool, bool, bool]:
    """Return (ctrl, alt, shift, win) currently pressed."""
    ctrl = _is_down(VK_CONTROL) or _is_down(VK_LCONTROL) or _is_down(VK_RCONTROL)
    alt = _is_down(VK_MENU) or _is_down(VK_LMENU) or _is_down(VK_RMENU)
    shift = _is_down(VK_SHIFT) or _is_down(VK_LSHIFT) or _is_down(VK_RSHIFT)
    win = _is_down(VK_LWIN) or _is_down(VK_RWIN)
    return ctrl, alt, shift, win


# ---------------- Text Injection ---------------- #

def _make_unicode_input(code_unit: int, keyup: bool = False) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = 0
    inp.u.ki.wScan = code_unit
    inp.u.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if keyup else 0)
    inp.u.ki.time = 0
    inp.u.ki.dwExtraInfo = EXTRA_INFO_MAGIC
    return inp


def _make_vk_input(vk: int, keyup: bool = False) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = vk
    inp.u.ki.wScan = 0
    inp.u.ki.dwFlags = KEYEVENTF_KEYUP if keyup else 0
    inp.u.ki.time = 0
    inp.u.ki.dwExtraInfo = EXTRA_INFO_MAGIC
    return inp


def send_unicode_text(text: str) -> bool:
    """Inject arbitrary Unicode text into the focused Windows control via SendInput."""
    if not text or user32 is None:
        return False
    # Encode as UTF-16LE to handle surrogate pairs cleanly
    raw = text.encode("utf-16-le")
    code_units = [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]
    events = []
    for cu in code_units:
        events.append(_make_unicode_input(cu, keyup=False))
        events.append(_make_unicode_input(cu, keyup=True))
    arr_type = INPUT * len(events)
    arr = arr_type(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    return sent == len(events)


def send_via_clipboard(text: str) -> bool:
    """Fallback injector: copies Unicode text to clipboard and presses Ctrl+V."""
    if not text or user32 is None or kernel32 is None:
        return False
    data = (text + "\x00").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            return False
    finally:
        user32.CloseClipboard()

    time.sleep(0.015)
    events = [
        _make_vk_input(VK_CONTROL, keyup=False),
        _make_vk_input(VK_V, keyup=False),
        _make_vk_input(VK_V, keyup=True),
        _make_vk_input(VK_CONTROL, keyup=True),
    ]
    arr = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    return sent == len(events)


def inject_text(text: str, mode: str = "unicode") -> bool:
    if mode == "clipboard":
        return send_via_clipboard(text)
    return send_unicode_text(text)


# ---------------- Overlay Style & Caret Locator ---------------- #

def enable_dpi_awareness() -> None:
    """Enable native Windows 11 Per-Monitor V2 DPI awareness for razor-sharp UI rendering."""
    if sys.platform != "win32" or user32 is None:
        return
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            return
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware.argtypes = []
        user32.SetProcessDPIAware.restype = wt.BOOL
        user32.SetProcessDPIAware()
    except Exception:
        pass


def apply_win11_rounded_style(hwnd: int, border_colorref: int = 0x0046332A) -> None:
    """Apply native Windows 11 rounded corners and subtle border via DwmSetWindowAttribute."""
    if dwmapi is None or user32 is None or not hwnd:
        return
    try:
        h = ctypes.c_void_p(hwnd)
        parent = user32.GetParent(h)
        target = ctypes.c_void_p(parent) if parent else h
        corner = wt.DWORD(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            target, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
        )
        color = wt.DWORD(border_colorref)
        dwmapi.DwmSetWindowAttribute(
            target, DWMWA_BORDER_COLOR, ctypes.byref(color), ctypes.sizeof(color)
        )
    except Exception:
        pass


def make_window_noactivate(hwnd: int, topmost: bool = True, rounded: bool = True) -> None:
    """Apply WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW (and optional WS_EX_TOPMOST + Win11 rounded corners)."""
    if user32 is None or not hwnd:
        return
    h = ctypes.c_void_p(hwnd)
    parent = user32.GetParent(h)
    target = ctypes.c_void_p(parent) if parent else h
    ex = user32.GetWindowLongPtrW(target, GWL_EXSTYLE)
    ex |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    if topmost:
        ex |= WS_EX_TOPMOST
    else:
        ex &= ~WS_EX_TOPMOST
    user32.SetWindowLongPtrW(target, GWL_EXSTYLE, ex)
    user32.SetWindowPos(
        target,
        HWND_TOPMOST if topmost else HWND_NOTOPMOST,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
    )
    if rounded:
        apply_win11_rounded_style(hwnd)


def get_caret_or_window_anchor(bar_width: int = 440, bar_height: int = 76,
                               refresh: bool = False) -> Tuple[int, int]:
    """Position the candidate bar close to the focused field, above first."""
    from src.candidate_anchor import focused_rect, place_candidate

    if user32 is None:
        return 400, 400

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                    ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

    user32.MonitorFromWindow.argtypes = [HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MonitorInfo)]
    user32.GetMonitorInfoW.restype = wt.BOOL
    fg = user32.GetForegroundWindow()
    work = (12, 12, user32.GetSystemMetrics(0) - 12, user32.GetSystemMetrics(1) - 48)
    if fg:
        monitor = user32.MonitorFromWindow(fg, 2)
        mi = MonitorInfo()
        mi.cbSize = ctypes.sizeof(mi)
        if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
            rc = mi.rcWork
            work = rc.left + 4, rc.top + 4, rc.right - 4, rc.bottom - 4
        pid = wt.DWORD(0)
        tid = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        caret = None
        if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
            rc = info.rcCaret
            if info.hwndCaret and rc.bottom > rc.top:
                pt = wt.POINT(rc.left, rc.top)
                if user32.ClientToScreen(info.hwndCaret, ctypes.byref(pt)):
                    caret = (pt.x, pt.y, pt.x + max(1, rc.right - rc.left), pt.y + rc.bottom - rc.top)
        accessible = focused_rect((fg, info.hwndFocus), refresh=refresh)
        if accessible:
            field, popup = accessible
            l, t, r, b = field
            if l < work[2] and r > work[0] and t < work[3] and b > work[1]:
                if caret and l - 4 <= caret[0] <= r + 4 and t - 4 <= caret[1] <= b + 4:
                    field = caret[0], t, r, b
                return place_candidate(field, popup, work, bar_width, bar_height)
        if caret:
            return place_candidate(caret, None, work, bar_width, bar_height)

        rect = wt.RECT()
        if user32.GetWindowRect(fg, ctypes.byref(rect)):
            x = (rect.left + rect.right - bar_width) // 2
            return max(work[0], min(x, work[2] - bar_width)), max(work[1], min(rect.bottom - bar_height - 54, work[3] - bar_height))
    return max(work[0], (work[0] + work[2] - bar_width) // 2), max(work[1], work[3] - bar_height - 48)


# ---------------- Low-Level Keyboard Hook ---------------- #

def query_windows_ime_is_chinese() -> Optional[bool]:
    """Query the foreground window's native Windows IME mode.

    Returns True when Traditional Chinese (中) mode is active, False when English (英/ENG)
    mode is active, or None if the target window did not respond.
    """
    if user32 is None or imm32 is None:
        return None
    try:
        fg = user32.GetForegroundWindow()
        if not fg:
            return None
        pid = wt.DWORD(0)
        tid = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        if not tid:
            return None
        hkl = user32.GetKeyboardLayout(tid)
        lang_id = int(hkl or 0) & 0xFFFF
        if lang_id != LANG_ZH_TW:
            return False

        focus_hwnd = fg
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndFocus:
            focus_hwnd = info.hwndFocus

        ime_hwnd = imm32.ImmGetDefaultIMEWnd(focus_hwnd) or imm32.ImmGetDefaultIMEWnd(fg)
        if not ime_hwnd:
            return None

        res_open = LRESULT(0)
        ok_open = user32.SendMessageTimeoutW(
            ime_hwnd, WM_IME_CONTROL, IMC_GETOPENSTATUS, 0, SMTO_ABORTIFHUNG, 30, ctypes.byref(res_open)
        )
        res_conv = LRESULT(0)
        ok_conv = user32.SendMessageTimeoutW(
            ime_hwnd, WM_IME_CONTROL, IMC_GETCONVERSIONMODE, 0, SMTO_ABORTIFHUNG, 30, ctypes.byref(res_conv)
        )
        if not ok_open and not ok_conv:
            return None
        return bool(res_open.value != 0 and (res_conv.value & IME_CMODE_NATIVE) != 0)
    except Exception:
        return None


@dataclass(frozen=True)
class KeyEvent:
    vk: int
    scan: int
    ctrl: bool
    alt: bool
    shift: bool
    win: bool
    is_toggle: bool = False
    is_ime_recheck: bool = False


class GlobalKeyboardHook:
    """Runs a WH_KEYBOARD_LL message loop on a dedicated daemon thread."""

    def __init__(
        self,
        should_intercept: Callable[[KeyEvent], bool],
        event_queue: queue.Queue,
        toggle_hotkey: str = "ctrl+alt+z",
        enable_right_shift_tap: Optional[Callable[[], bool]] = None,
        get_debounce_ms: Optional[Callable[[], int]] = None,
    ) -> None:
        self._should_intercept = should_intercept
        self._queue = event_queue
        self._toggle_hotkey = toggle_hotkey.lower()
        self._enable_rshift_tap = enable_right_shift_tap
        self._get_debounce_ms = get_debounce_ms
        self._last_keydown_time: dict[int, float] = {}
        self._rshift_down_time: Optional[float] = None
        self._rshift_dirty: bool = False
        self._hook_handle: Optional[int] = None
        self._thread_id: int = 0
        self._thread: Optional[threading.Thread] = None
        self._cb_ref: Optional[HOOKPROC] = None  # Keep strong reference to avoid GC!
        self._running = threading.Event()
        self.error: Optional[str] = None

    def _is_toggle_event(self, vk: int, ctrl: bool, alt: bool, shift: bool) -> bool:
        if self._toggle_hotkey == "ctrl+alt+z":
            return ctrl and alt and not shift and vk == VK_Z
        return ctrl and alt and not shift and vk == VK_Z

    def _hook_callback(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode >= 0:
            kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            # NEVER self-intercept injected keys
            if (kb.flags & LLKHF_INJECTED) or kb.dwExtraInfo == EXTRA_INFO_MAGIC:
                return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

            vk = int(kb.vkCode)

            # Track single-tap Right Shift (NEVER swallow keydown or keyup!)
            if vk == VK_RSHIFT:
                if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    if self._rshift_down_time is None:
                        self._rshift_down_time = time.monotonic()
                        self._rshift_dirty = False
                elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                    t_down = self._rshift_down_time
                    dirty = self._rshift_dirty
                    self._rshift_down_time = None
                    self._rshift_dirty = False
                    do_toggle = bool(
                        t_down is not None
                        and not dirty
                        and (time.monotonic() - t_down) < 0.35
                        and (self._enable_rshift_tap is None or self._enable_rshift_tap())
                    )
                    self._queue.put(
                        KeyEvent(
                            vk=vk,
                            scan=int(kb.scanCode),
                            ctrl=False,
                            alt=False,
                            shift=False,
                            win=False,
                            is_toggle=do_toggle,
                            is_ime_recheck=True,
                        )
                    )
                return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

            if wParam in (WM_KEYUP, WM_SYSKEYUP) and vk in (
                VK_SHIFT,
                VK_LSHIFT,
                VK_CONTROL,
                VK_LCONTROL,
                VK_RCONTROL,
                VK_MENU,
                VK_LMENU,
                VK_RMENU,
                VK_CAPITAL,
                VK_SPACE,
            ):
                # Non-blocking signal for main thread to re-query Windows IME 中/英 status
                self._queue.put(
                    KeyEvent(
                        vk=vk,
                        scan=int(kb.scanCode),
                        ctrl=False,
                        alt=False,
                        shift=False,
                        win=False,
                        is_ime_recheck=True,
                    )
                )

            if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                # Any other key pressed while Right Shift is held cancels tap-toggle
                if self._rshift_down_time is not None:
                    self._rshift_dirty = True

                # Ignore pure modifier presses
                if vk in (
                    VK_SHIFT,
                    VK_LSHIFT,
                    VK_CONTROL,
                    VK_LCONTROL,
                    VK_RCONTROL,
                    VK_MENU,
                    VK_LMENU,
                    VK_RMENU,
                    VK_LWIN,
                    VK_RWIN,
                ):
                    return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

                ctrl, alt, shift, win = get_modifiers()
                is_toggle = self._is_toggle_event(vk, ctrl, alt, shift)
                evt = KeyEvent(
                    vk=vk,
                    scan=int(kb.scanCode),
                    ctrl=ctrl,
                    alt=alt,
                    shift=shift,
                    win=win,
                    is_toggle=is_toggle,
                )
                if is_toggle:
                    self._queue.put(evt)
                    return 1  # Swallow toggle hotkey

                # Pass through Win+key and non-compose Alt/Ctrl shortcuts quickly
                if win:
                    return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

                try:
                    if self._should_intercept(evt):
                        # Rapid Trigger / Hall-Effect debounce guard (skip Backspace & navigation)
                        if (
                            self._get_debounce_ms is not None
                            and vk not in (VK_BACK, VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN, VK_TAB, VK_RETURN, VK_ESCAPE)
                        ):
                            deb_ms = int(self._get_debounce_ms() or 0)
                            if deb_ms > 0:
                                now_m = time.monotonic()
                                prev_m = self._last_keydown_time.get(vk, 0.0)
                                if (now_m - prev_m) * 1000.0 < deb_ms:
                                    return 1  # Swallow bounce
                                self._last_keydown_time[vk] = now_m
                        self._queue.put(evt)
                        return 1  # Swallow key; app thread handles it
                except Exception:
                    # Never crash inside a Windows hook callback
                    pass

        return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

    def start(self) -> bool:
        if user32 is None:
            self.error = "僅支援 Windows 系統"
            return False
        if self._thread and self._thread.is_alive():
            return True
        ready = threading.Event()

        def _loop() -> None:
            self._thread_id = int(kernel32.GetCurrentThreadId())
            self._cb_ref = HOOKPROC(self._hook_callback)
            hmod = kernel32.GetModuleHandleW(None)
            self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._cb_ref, None, 0)
            if not self._hook_handle:
                err = ctypes.get_last_error()
                # Try with explicit module handle
                self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._cb_ref, hmod, 0)
                if not self._hook_handle:
                    self.error = f"SetWindowsHookExW 失敗 (error={err}/{ctypes.get_last_error()})"
                    ready.set()
                    return
            self._running.set()
            ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None
            self._running.clear()

        self._thread = threading.Thread(target=_loop, name="BlindZhuyin-Hook", daemon=True)
        self._thread.start()
        ready.wait(timeout=3.0)
        return self._running.is_set()

    def stop(self) -> None:
        if user32 is not None and self._thread_id and self._running.is_set():
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
