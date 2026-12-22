"""Resolve focused text fields through Windows UI Automation without blocking the UI."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as wt
import math
import threading
import time
import uuid

Rect = tuple[int, int, int, int]
_lock = threading.Lock()
_ready = threading.Event()
_cache = None
_pending = False
_last_request = 0.0


def _guid(value):
    return (c.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


def _method(obj, index, *types):
    table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p))).contents
    return c.WINFUNCTYPE(c.c_long, c.c_void_p, *types)(table[index])


def _release(obj):
    if obj:
        _method(obj, 2)(obj)


class _Variant(c.Structure):
    _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3),
                ("data", c.c_void_p * 2)]


def _property(element, prop, oleaut):
    value = _Variant()
    if _method(element, 10, c.c_int, c.POINTER(_Variant))(element, prop, c.byref(value)) < 0:
        return None
    try:
        if value.vt == 3:
            return c.c_int.from_buffer(value, 8).value
        if value.vt != 0x2005 or not value.data[0]:
            return None
        array = c.c_void_p(value.data[0])
        low, high = c.c_long(), c.c_long()
        if (oleaut.SafeArrayGetDim(array) != 1 or
                oleaut.SafeArrayGetLBound(array, 1, c.byref(low)) < 0 or
                oleaut.SafeArrayGetUBound(array, 1, c.byref(high)) < 0 or
                high.value - low.value != 3):
            return None
        data = c.c_void_p()
        if oleaut.SafeArrayAccessData(array, c.byref(data)) < 0:
            return None
        try:
            return tuple(c.cast(data, c.POINTER(c.c_double))[i] for i in range(4))
        finally:
            oleaut.SafeArrayUnaccessData(array)
    finally:
        oleaut.VariantClear(c.byref(value))


def _rect(element, oleaut):
    raw = _property(element, 30001, oleaut)  # BoundingRectangle
    if not isinstance(raw, tuple) or not all(map(math.isfinite, raw)):
        return None
    x, y, w, h = raw
    if w <= 0 or h <= 0:
        return None
    return round(x), round(y), round(x + w), round(y + h)


def _query():
    ole32, oleaut = c.WinDLL("ole32"), c.WinDLL("oleaut32")
    ole32.CoInitializeEx.argtypes = [c.c_void_p, c.c_ulong]
    ole32.CoCreateInstance.argtypes = [c.c_void_p, c.c_void_p, c.c_ulong, c.c_void_p, c.POINTER(c.c_void_p)]
    oleaut.SafeArrayGetDim.argtypes = [c.c_void_p]
    oleaut.SafeArrayGetLBound.argtypes = [c.c_void_p, c.c_uint, c.POINTER(c.c_long)]
    oleaut.SafeArrayGetUBound.argtypes = [c.c_void_p, c.c_uint, c.POINTER(c.c_long)]
    oleaut.SafeArrayAccessData.argtypes = [c.c_void_p, c.POINTER(c.c_void_p)]
    oleaut.SafeArrayUnaccessData.argtypes = [c.c_void_p]
    oleaut.VariantClear.argtypes = [c.POINTER(_Variant)]
    if ole32.CoInitializeEx(None, 0) < 0:
        return None
    client, focused, walker, hit = (c.c_void_p() for _ in range(4))
    try:
        clsid = _guid("ff48dba4-60ef-4201-aa87-54103eef594e")
        iid = _guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")
        if ole32.CoCreateInstance(c.byref(clsid), None, 1, c.byref(iid), c.byref(client)) < 0:
            return None
        if _method(client, 8, c.POINTER(c.c_void_p))(client, c.byref(focused)) < 0 or not focused:
            return None
        # Edit, ComboBox and Document (the latter only with a reasonably sized rect).
        control = _property(focused, 30003, oleaut)
        field = _rect(focused, oleaut)
        if control not in (50003, 50004, 50030) or not field:
            return None
        l, t, r, b = field
        if control == 50030 and b - t > 360:
            return None
        popup = None
        # If a list is immediately beneath the field, find the list bounds via hit testing.
        point = wt.POINT((l + r) // 2, b + 12)
        if (_method(client, 7, wt.POINT, c.POINTER(c.c_void_p))(client, point, c.byref(hit)) >= 0 and hit and
                _method(client, 16, c.POINTER(c.c_void_p))(client, c.byref(walker)) >= 0 and walker):
            for _ in range(6):
                kind = _property(hit, 30003, oleaut)
                bounds = _rect(hit, oleaut)
                if kind in (50008, 50009, 50023) and bounds:
                    pl, pt, pr, pb = bounds
                    if b - 4 <= pt <= b + 45 and pb > b + 16 and pl < r and pr > l:
                        popup = bounds
                        break
                parent = c.c_void_p()
                if _method(walker, 3, c.c_void_p, c.POINTER(c.c_void_p))(walker, hit, c.byref(parent)) < 0 or not parent:
                    break
                _release(hit)
                hit = parent
        return field, popup
    finally:
        for obj in (hit, walker, focused, client):
            _release(obj)
        ole32.CoUninitialize()


def _run(key):
    global _cache, _pending
    result = None
    try:
        result = _query()
    except (OSError, ValueError, TypeError, AttributeError):
        result = None
    finally:
        with _lock:
            _cache = (key, time.monotonic(), result)
            _pending = False
            _ready.set()


def focused_rect(key, refresh=False):
    """Resolve a new composition's field with a short, bounded wait for UIA."""
    global _pending, _last_request
    now = time.monotonic()
    with _lock:
        cached = _cache if _cache and _cache[0] == key and now - _cache[1] < 1.0 else None
        if not _pending and (refresh or not cached) and now - _last_request >= 0.15:
            _pending = True
            _last_request = now
            _ready.clear()
            threading.Thread(target=_run, args=(key,), daemon=True).start()
        waiting = refresh and not cached and _pending
    if waiting:
        _ready.wait(0.075)
        with _lock:
            cached = _cache if _cache and _cache[0] == key and time.monotonic() - _cache[1] < 1.0 else None
    return cached[2] if cached else None


def place_candidate(field, popup, work, width, height, gap=8):
    """Prefer immediately above the focused field; otherwise place it below."""
    l, t, r, b = field
    wl, wt_, wr, wb = work
    x = max(wl, min(l, wr - width))
    above = t - height - gap
    if above >= wt_:
        return x, above
    below = b + gap
    if popup:
        pl, pt, pr, pb = popup
        if x < pr and x + width > pl and below < pb and below + height > pt:
            if pr + gap + width <= wr:
                x = pr + gap
            elif pl - gap - width >= wl:
                x = pl - gap - width
            elif pb + gap + height <= wb:
                below = pb + gap
    return x, max(wt_, min(below, wb - height))
