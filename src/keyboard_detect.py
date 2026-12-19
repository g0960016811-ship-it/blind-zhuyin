"""USB/HID external keyboard detection, built-in physical geometry profiles, and AI profile cache."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def default_profiles_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    d = Path(appdata) / "BlindZhuyin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "keyboard_profiles.json"


@dataclass
class DetectedKeyboard:
    instance_id: str
    friendly_name: str
    bus_reported_name: str = ""
    vid: str = ""
    pid: str = ""
    is_internal_ps2: bool = False
    has_mouse_sibling: bool = False
    priority_score: int = 0

    @property
    def display_name(self) -> str:
        name = (self.bus_reported_name or self.friendly_name or "未知鍵盤").strip()
        if self.vid and self.pid:
            return f"{name} (VID:{self.vid} PID:{self.pid})"
        return name


@dataclass
class KeyboardProfile:
    profile_id: str
    model_name: str
    vid: str = ""
    pid: str = ""
    form_factor: str = "100%"  # "60%", "65%", "75%", "tkl", "100%", "laptop_compact", "iso", "ortho"
    key_pitch_mm: float = 19.05
    row_stagger: List[float] = field(default_factory=lambda: [0.0, 0.5, 0.75, 1.25])
    row_pitch_y_ratio: float = 1.0
    top_row_reach_factor: float = 1.0
    is_hall_effect: bool = False
    debounce_ms: int = 0
    has_dedicated_arrows: bool = True
    extra_key_neighbor_penalty: float = 1.05
    source: str = "builtin"  # "builtin", "ai", "manual"
    notes: str = ""

    def sanitized(self) -> KeyboardProfile:
        """Clamp numeric fields to safe physical bounds."""
        stagger = list(self.row_stagger) if len(self.row_stagger) == 4 else [0.0, 0.5, 0.75, 1.25]
        stagger = [max(-0.5, min(2.0, float(v))) for v in stagger]
        pitch = max(14.0, min(23.0, float(self.key_pitch_mm)))
        y_ratio = max(0.75, min(1.3, float(self.row_pitch_y_ratio)))
        top_reach = max(0.7, min(1.25, float(self.top_row_reach_factor)))
        deb = max(0, min(150, int(self.debounce_ms)))
        extra_pen = max(0.55, min(1.8, float(self.extra_key_neighbor_penalty)))
        return KeyboardProfile(
            profile_id=self.profile_id or "custom",
            model_name=(self.model_name or "Custom Keyboard").strip()[:80],
            vid=self.vid.upper().strip(),
            pid=self.pid.upper().strip(),
            form_factor=self.form_factor or "100%",
            key_pitch_mm=pitch,
            row_stagger=stagger,
            row_pitch_y_ratio=y_ratio,
            top_row_reach_factor=top_reach,
            is_hall_effect=bool(self.is_hall_effect),
            debounce_ms=deb,
            has_dedicated_arrows=bool(self.has_dedicated_arrows),
            extra_key_neighbor_penalty=extra_pen,
            source=self.source or "manual",
            notes=(self.notes or "").strip()[:240],
        )


# Built-in presets selectable in Settings and matched by hardware detector
PRESET_PROFILES: Dict[str, KeyboardProfile] = {
    "aula_win60_he": KeyboardProfile(
        profile_id="aula_win60_he",
        model_name="AULA WIN 60 HE (60% 磁軸鍵盤)",
        vid="2E3C",
        pid="C365",
        form_factor="60%",
        key_pitch_mm=19.05,
        row_stagger=[0.0, 0.5, 0.75, 1.25],
        row_pitch_y_ratio=1.0,
        top_row_reach_factor=0.92,
        is_hall_effect=True,
        debounce_ms=45,
        has_dedicated_arrows=False,
        extra_key_neighbor_penalty=0.85,
        source="builtin",
        notes="60% 61 鍵無獨立方向鍵與 F 排；已啟用磁軸 Rapid Trigger 45ms 防連點、降低鄰近誤觸懲罰，並支援 [ / ] 選字。",
    ),
    "ansi_standard": KeyboardProfile(
        profile_id="ansi_standard",
        model_name="標準 100% / TKL 機械鍵盤 (ANSI)",
        form_factor="100%",
        key_pitch_mm=19.05,
        row_stagger=[0.0, 0.5, 0.75, 1.25],
        row_pitch_y_ratio=1.0,
        top_row_reach_factor=1.0,
        is_hall_effect=False,
        debounce_ms=0,
        has_dedicated_arrows=True,
        extra_key_neighbor_penalty=1.05,
        source="builtin",
        notes="標準美式 ANSI 19.05mm 鍵距。",
    ),
    "compact_65_75": KeyboardProfile(
        profile_id="compact_65_75",
        model_name="65% / 75% 緊湊機械鍵盤",
        form_factor="65%",
        key_pitch_mm=19.05,
        row_stagger=[0.0, 0.5, 0.75, 1.25],
        row_pitch_y_ratio=1.0,
        top_row_reach_factor=0.95,
        is_hall_effect=False,
        debounce_ms=0,
        has_dedicated_arrows=True,
        extra_key_neighbor_penalty=1.0,
        source="builtin",
        notes="65%/75% 緊湊排列，略為放寬數字/聲調排誤觸距離。",
    ),
    "laptop_compact": KeyboardProfile(
        profile_id="laptop_compact",
        model_name='筆電緊湊鍵盤 (14" / 18.2mm)',
        form_factor="laptop_compact",
        key_pitch_mm=18.2,
        row_stagger=[0.0, 0.5, 0.75, 1.25],
        row_pitch_y_ratio=0.96,
        top_row_reach_factor=0.92,
        is_hall_effect=False,
        debounce_ms=0,
        has_dedicated_arrows=True,
        extra_key_neighbor_penalty=0.95,
        source="builtin",
        notes="筆電短行程緊湊鍵距（約 18.2mm），鄰近誤觸較頻繁。",
    ),
    "iso_eu": KeyboardProfile(
        profile_id="iso_eu",
        model_name="ISO 歐規鍵盤",
        form_factor="iso",
        key_pitch_mm=19.05,
        row_stagger=[0.0, 0.5, 0.75, 1.0],
        row_pitch_y_ratio=1.0,
        top_row_reach_factor=1.0,
        is_hall_effect=False,
        debounce_ms=0,
        has_dedicated_arrows=True,
        extra_key_neighbor_penalty=1.05,
        source="builtin",
        notes="ISO 排列底排位移稍小。",
    ),
    "ortho": KeyboardProfile(
        profile_id="ortho",
        model_name="直列鍵盤 (Ortholinear)",
        form_factor="ortho",
        key_pitch_mm=19.05,
        row_stagger=[0.0, 0.0, 0.0, 0.0],
        row_pitch_y_ratio=1.0,
        top_row_reach_factor=1.0,
        is_hall_effect=False,
        debounce_ms=0,
        has_dedicated_arrows=True,
        extra_key_neighbor_penalty=1.05,
        source="builtin",
        notes="直列對齊無橫向錯位。",
    ),
}

KNOWN_VID_PID: Dict[Tuple[str, str], str] = {
    ("2E3C", "C365"): "aula_win60_he",
}

_MOUSE_PATTERNS = re.compile(
    r"(mouse|x23\s*pro|viper|deathadder|superlight|g\s*pro|basilisk|pulsar|lamzu|finalmouse|sprime|eweadn\s*x\d+)",
    re.IGNORECASE,
)
_KEYBOARD_PATTERNS = re.compile(
    r"(win\s*60|win\s*68|aula|wooting|keychron|ducky|filco|leopold|akko|melgeek|nuphy|drunkdeer|"
    r"logitech|razer|corsair|steelseries|hyperx|vgn|atk|monsgeek|royal\s*kludge|rk\d+|epomaker|cidoo|"
    r"gmmk|glorious|realforce|hhkb|varmilo|ikbc|mistel|irocks|rog\s*azoth|rog\s*falchion|"
    r"apex\s*pro|huntsman|blackwidow|k6\d|k7\d|k8\d|60%|65%|75%|he\b|magnetic|mechanical|keyboard)",
    re.IGNORECASE,
)


def _score_candidate(dev: DetectedKeyboard) -> int:
    score = 0
    if dev.is_internal_ps2:
        score -= 50
    vid_pid = (dev.vid.upper(), dev.pid.upper())
    if vid_pid in KNOWN_VID_PID:
        score += 200
    bus_name = (dev.bus_reported_name or "").strip()
    is_specific_kbd_name = bool(
        bus_name and bus_name.lower() != "hid keyboard device" and _KEYBOARD_PATTERNS.search(bus_name)
    )
    combined = f"{bus_name} {dev.friendly_name}".strip()
    if combined:
        if _MOUSE_PATTERNS.search(combined):
            score -= 120
        if is_specific_kbd_name:
            score += 80
        # Has an explicit non-generic bus-reported name
        if bus_name and bus_name.lower() != "hid keyboard device":
            score += 20
    if dev.has_mouse_sibling and (vid_pid not in KNOWN_VID_PID) and not is_specific_kbd_name:
        score -= 100
    if dev.vid and dev.pid:
        score += 10
    return score


def is_real_external_keyboard(dev: DetectedKeyboard) -> bool:
    """Return True only for actual external keyboards (excludes PS/2, virtual HID, and mice)."""
    if dev.is_internal_ps2:
        return False
    iid = (dev.instance_id or "").upper()
    if "VHF" in iid or iid.startswith("ACPI\\"):
        return False
    has_vp = bool(dev.vid and dev.pid)
    is_bt = "BTH" in iid or "BLUETOOTH" in iid
    if not has_vp and not is_bt:
        return False
    vid_pid = (dev.vid.upper(), dev.pid.upper())
    if vid_pid in KNOWN_VID_PID:
        return True
    bus_name = (dev.bus_reported_name or "").strip()
    combined = f"{bus_name} {dev.friendly_name}".strip()
    if combined and _MOUSE_PATTERNS.search(combined):
        return False
    is_specific_kbd_name = bool(
        bus_name and bus_name.lower() != "hid keyboard device" and _KEYBOARD_PATTERNS.search(bus_name)
    )
    if dev.has_mouse_sibling and not is_specific_kbd_name:
        return False
    return True


def get_external_keyboards(devices: List[DetectedKeyboard]) -> List[DetectedKeyboard]:
    """Filter ranked detected devices down to real external keyboards only."""
    return [d for d in devices if is_real_external_keyboard(d)]


def parse_vid_pid(instance_id: str) -> Tuple[str, str]:
    m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", instance_id or "")
    if m:
        return m.group(1).upper(), m.group(2).upper()
    return "", ""


def rank_detected_keyboards(devices: List[DetectedKeyboard]) -> List[DetectedKeyboard]:
    """Assign priority scores and sort external real keyboards above mice and PS/2."""
    dedup: Dict[str, DetectedKeyboard] = {}
    for d in devices:
        d.priority_score = _score_candidate(d)
        key = f"{d.vid}:{d.pid}" if (d.vid and d.pid) else d.instance_id
        prev = dedup.get(key)
        if prev is None or d.priority_score > prev.priority_score or (
            d.bus_reported_name and not prev.bus_reported_name
        ):
            dedup[key] = d
    ranked = list(dedup.values())
    ranked.sort(key=lambda x: x.priority_score, reverse=True)
    return ranked


def _raw_input_path_to_instance_id(device_path: str) -> str:
    """Convert a Win32 RawInput device path to a PnP instance ID.

    Example:
        r'\\\\?\\HID#VID_2E3C&PID_C365&MI_00#8&1720edc&0&0000#{884b96c3-...}'
        -> r'HID\\VID_2E3C&PID_C365&MI_00\\8&1720edc&0&0000'
    """
    path = (device_path or "").strip()
    if path.startswith("\\\\?\\"):
        path = path[4:]
    parts = [p for p in path.split("#") if p]
    if len(parts) >= 3:
        return "\\".join(parts[:3])
    return path.replace("#", "\\")


def _detect_keyboards_native_win32() -> Optional[List[DetectedKeyboard]]:
    """Instant (<100ms) keyboard detection via Win32 RawInput + CfgMgr32 (no subprocess)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        class RAWINPUTDEVICELIST(ctypes.Structure):
            _fields_ = [("hDevice", ctypes.c_void_p), ("dwType", wt.DWORD)]

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wt.DWORD),
                ("Data2", wt.WORD),
                ("Data3", wt.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class DEVPROPKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wt.ULONG)]

        RIM_TYPEMOUSE = 0
        RIM_TYPEKEYBOARD = 1
        RIDI_DEVICENAME = 0x20000007
        UINT_ERR = 0xFFFFFFFF

        dev_guid = GUID(
            0xA45C254E,
            0xDF1C,
            0x4EFD,
            (ctypes.c_ubyte * 8)(0x80, 0x20, 0x67, 0xD1, 0x46, 0xA8, 0x50, 0xE0),
        )
        DEVPKEY_DEV_DESC = DEVPROPKEY(dev_guid, 2)
        DEVPKEY_FRIENDLY_NAME = DEVPROPKEY(dev_guid, 14)
        DEVPKEY_BUS_DESC = DEVPROPKEY(
            GUID(
                0x540B947E,
                0x8B40,
                0x45BC,
                (ctypes.c_ubyte * 8)(0xA8, 0xA2, 0x6A, 0x0B, 0x89, 0x4C, 0xBD, 0xA2),
            ),
            4,
        )

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetRawInputDeviceList.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wt.UINT),
            wt.UINT,
        ]
        user32.GetRawInputDeviceList.restype = wt.UINT
        user32.GetRawInputDeviceInfoW.argtypes = [
            ctypes.c_void_p,
            wt.UINT,
            ctypes.c_void_p,
            ctypes.POINTER(wt.UINT),
        ]
        user32.GetRawInputDeviceInfoW.restype = wt.UINT

        cfgmgr32 = ctypes.WinDLL("cfgmgr32", use_last_error=True)
        cfgmgr32.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(wt.DWORD), wt.LPCWSTR, wt.ULONG]
        cfgmgr32.CM_Locate_DevNodeW.restype = wt.DWORD
        cfgmgr32.CM_Get_Parent.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD, wt.ULONG]
        cfgmgr32.CM_Get_Parent.restype = wt.DWORD
        cfgmgr32.CM_Get_Device_IDW.argtypes = [wt.DWORD, wt.LPWSTR, wt.ULONG, wt.ULONG]
        cfgmgr32.CM_Get_Device_IDW.restype = wt.DWORD
        cfgmgr32.CM_Get_DevNode_PropertyW.argtypes = [
            wt.DWORD,
            ctypes.POINTER(DEVPROPKEY),
            ctypes.POINTER(wt.ULONG),
            ctypes.c_void_p,
            ctypes.POINTER(wt.ULONG),
            wt.ULONG,
        ]
        cfgmgr32.CM_Get_DevNode_PropertyW.restype = wt.DWORD

        def _get_prop_str(devinst: int, key: DEVPROPKEY) -> str:
            ptype = wt.ULONG(0)
            sz = wt.ULONG(0)
            cfgmgr32.CM_Get_DevNode_PropertyW(
                devinst, ctypes.byref(key), ctypes.byref(ptype), None, ctypes.byref(sz), 0
            )
            if sz.value <= 2:
                return ""
            buf = ctypes.create_unicode_buffer(sz.value // 2 + 1)
            rc = cfgmgr32.CM_Get_DevNode_PropertyW(
                devinst, ctypes.byref(key), ctypes.byref(ptype), buf, ctypes.byref(sz), 0
            )
            return buf.value.strip() if rc == 0 else ""

        entry_sz = ctypes.sizeof(RAWINPUTDEVICELIST)
        num = wt.UINT(0)
        rc = user32.GetRawInputDeviceList(None, ctypes.byref(num), entry_sz)
        if rc == UINT_ERR:
            return None
        if num.value == 0:
            return []

        arr = (RAWINPUTDEVICELIST * num.value)()
        written = user32.GetRawInputDeviceList(arr, ctypes.byref(num), entry_sz)
        if written == UINT_ERR:
            return None

        mouse_vps: set[Tuple[str, str]] = set()
        kbd_inst_ids: List[str] = []

        for idx in range(written):
            item = arr[idx]
            if item.dwType not in (RIM_TYPEMOUSE, RIM_TYPEKEYBOARD):
                continue
            sz = wt.UINT(0)
            info_rc = user32.GetRawInputDeviceInfoW(item.hDevice, RIDI_DEVICENAME, None, ctypes.byref(sz))
            if info_rc == UINT_ERR or sz.value == 0:
                continue
            buf = ctypes.create_unicode_buffer(sz.value + 1)
            info_rc = user32.GetRawInputDeviceInfoW(item.hDevice, RIDI_DEVICENAME, buf, ctypes.byref(sz))
            if info_rc == UINT_ERR:
                continue
            inst_id = _raw_input_path_to_instance_id(buf.value)
            if not inst_id:
                continue
            if item.dwType == RIM_TYPEMOUSE:
                vid, pid = parse_vid_pid(inst_id)
                if vid and pid:
                    mouse_vps.add((vid, pid))
            else:
                kbd_inst_ids.append(inst_id)

        devices: List[DetectedKeyboard] = []
        id_buf = ctypes.create_unicode_buffer(512)
        for inst_id in kbd_inst_ids:
            vid, pid = parse_vid_pid(inst_id)
            friendly = ""
            bus_name = ""
            devinst = wt.DWORD(0)
            if cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(devinst), inst_id, 0) == 0:
                friendly = _get_prop_str(devinst.value, DEVPKEY_FRIENDLY_NAME) or _get_prop_str(
                    devinst.value, DEVPKEY_DEV_DESC
                )
                cur = devinst.value
                for _ in range(4):
                    if not cur:
                        break
                    if cfgmgr32.CM_Get_Device_IDW(cur, id_buf, len(id_buf), 0) != 0:
                        break
                    cur_id_up = id_buf.value.upper()
                    if cur_id_up.startswith("USB\\ROOT_HUB"):
                        break
                    if not (
                        cur_id_up.startswith("HID\\")
                        or cur_id_up.startswith("USB\\")
                        or cur_id_up.startswith("BTH")
                    ):
                        break
                    desc = _get_prop_str(cur, DEVPKEY_BUS_DESC)
                    if desc:
                        bus_name = desc
                        break
                    parent = wt.DWORD(0)
                    if cfgmgr32.CM_Get_Parent(ctypes.byref(parent), cur, 0) != 0:
                        break
                    cur = parent.value

            devices.append(
                DetectedKeyboard(
                    instance_id=inst_id,
                    friendly_name=friendly,
                    bus_reported_name=bus_name,
                    vid=vid,
                    pid=pid,
                    is_internal_ps2=inst_id.upper().startswith("ACPI\\"),
                    has_mouse_sibling=bool(vid and pid and (vid, pid) in mouse_vps),
                )
            )

        return rank_detected_keyboards(devices)
    except Exception:
        return None


def _detect_keyboards_powershell_fallback(timeout_sec: float = 8.0) -> Tuple[bool, List[DetectedKeyboard]]:
    """Targeted PowerShell PnP fallback (only queries Keyboard and Mouse classes)."""
    ps_script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$kbds = Get-PnpDevice -Class Keyboard -Status OK
$mice = Get-PnpDevice -Class Mouse -Status OK
$mouseVps = @{}
foreach ($m in $mice) {
    if ($m.InstanceId -match 'VID_([0-9A-F]{4})&PID_([0-9A-F]{4})') {
        $mouseVps["$($matches[1].ToUpper()):$($matches[2].ToUpper())"] = $true
    }
}
$out = @()
foreach ($k in $kbds) {
    $id = [string]$k.InstanceId
    $vid = ''; $pidv = ''; $bus = ''; $hasMouse = $false
    if ($id -match 'VID_([0-9A-F]{4})&PID_([0-9A-F]{4})') {
        $vid = $matches[1].ToUpper()
        $pidv = $matches[2].ToUpper()
        $vp = "$($vid):$($pidv)"
        if ($mouseVps.ContainsKey($vp)) { $hasMouse = $true }
    }
    $out += [PSCustomObject]@{
        instance_id = $id
        friendly_name = [string]$k.FriendlyName
        bus_reported_name = $bus
        vid = $vid
        pid = $pidv
        is_internal_ps2 = ($id -match '^ACPI\\')
        has_mouse_sibling = $hasMouse
    }
}
$out | ConvertTo-Json -Compress
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            creationflags=0x08000000 if sys.platform == "win32" else 0,  # CREATE_NO_WINDOW
        )
    except Exception:
        return False, []

    raw = (proc.stdout or "").strip()
    if proc.returncode != 0 or not raw:
        return False, []

    try:
        parsed = json.loads(raw)
    except Exception:
        return False, []
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return False, []

    devices: List[DetectedKeyboard] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        devices.append(
            DetectedKeyboard(
                instance_id=str(item.get("instance_id", "")),
                friendly_name=str(item.get("friendly_name", "")),
                bus_reported_name=str(item.get("bus_reported_name", "")),
                vid=str(item.get("vid", "")).upper(),
                pid=str(item.get("pid", "")).upper(),
                is_internal_ps2=bool(item.get("is_internal_ps2", False)),
                has_mouse_sibling=bool(item.get("has_mouse_sibling", False)),
            )
        )
    return True, rank_detected_keyboards(devices)


def detect_connected_keyboards_checked(timeout_sec: float = 8.0) -> Tuple[bool, List[DetectedKeyboard]]:
    """Detect connected Windows keyboards, returning (scan_ok, ranked_devices).

    Callers should treat scan_ok=False as a transient failure rather than "unplugged".
    """
    if sys.platform != "win32":
        return False, []

    native = _detect_keyboards_native_win32()
    if native is not None:
        return True, native

    return _detect_keyboards_powershell_fallback(timeout_sec=timeout_sec)


def detect_connected_keyboards(timeout_sec: float = 8.0) -> List[DetectedKeyboard]:
    """Detect connected Windows USB/HID/PS2 keyboards (native Win32 first, PS fallback)."""
    _, devices = detect_connected_keyboards_checked(timeout_sec=timeout_sec)
    return devices


def match_builtin_profile(detected: Optional[DetectedKeyboard], model_name_hint: str = "") -> Optional[KeyboardProfile]:
    """Match a detected keyboard or typed model name to a built-in physical profile."""
    if detected is not None:
        pid_key = KNOWN_VID_PID.get((detected.vid.upper(), detected.pid.upper()))
        if pid_key and pid_key in PRESET_PROFILES:
            return PRESET_PROFILES[pid_key]

    text = f"{model_name_hint} {detected.bus_reported_name if detected else ''} {detected.friendly_name if detected else ''}".strip()
    if not text:
        return None
    if re.search(r"win\s*60\s*he|aula.*win\s*60", text, re.IGNORECASE):
        return PRESET_PROFILES["aula_win60_he"]
    if re.search(r"\b60%\b|\b61[\s-]?key|\bwin\s*60|\bwooting\s*60", text, re.IGNORECASE):
        is_he = bool(re.search(r"\bhe\b|magnetic|磁軸|hall", text, re.IGNORECASE))
        return KeyboardProfile(
            profile_id="detected_60",
            model_name=model_name_hint or (detected.bus_reported_name if detected else "60% Keyboard"),
            vid=detected.vid if detected else "",
            pid=detected.pid if detected else "",
            form_factor="60%",
            key_pitch_mm=19.05,
            row_stagger=[0.0, 0.5, 0.75, 1.25],
            row_pitch_y_ratio=1.0,
            top_row_reach_factor=0.92,
            is_hall_effect=is_he,
            debounce_ms=45 if is_he else 0,
            has_dedicated_arrows=False,
            extra_key_neighbor_penalty=0.85 if is_he else 0.98,
            source="builtin",
            notes="60% 緊湊配置（無獨立方向鍵與 F 排）。",
        )
    if re.search(r"\b(65%|68|75%|win\s*68|k65|k75)", text, re.IGNORECASE):
        return PRESET_PROFILES["compact_65_75"]
    if re.search(r"ortho|直列|planck|preonic", text, re.IGNORECASE):
        return PRESET_PROFILES["ortho"]
    if re.search(r"\biso\b|歐規", text, re.IGNORECASE):
        return PRESET_PROFILES["iso_eu"]
    if re.search(r"laptop|notebook|筆電", text, re.IGNORECASE):
        return PRESET_PROFILES["laptop_compact"]
    return None


def load_saved_profiles(path: Optional[Path | str] = None) -> Dict[str, KeyboardProfile]:
    p = Path(path) if path is not None else default_profiles_path()
    try:
        if not p.exists():
            return {}
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: Dict[str, KeyboardProfile] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if not isinstance(v, dict):
                continue
            try:
                known = {f.name for f in KeyboardProfile.__dataclass_fields__.values()}
                filtered = {fk: fv for fk, fv in v.items() if fk in known}
                out[k] = KeyboardProfile(**filtered).sanitized()
            except Exception:
                continue
    return out


def save_profile(profile: KeyboardProfile, path: Optional[Path | str] = None) -> Path:
    p = Path(path) if path is not None else default_profiles_path()
    existing = load_saved_profiles(p)
    clean = profile.sanitized()
    existing[clean.profile_id] = clean
    p.parent.mkdir(parents=True, exist_ok=True)
    serial = {k: asdict(v) for k, v in existing.items()}
    p.write_text(json.dumps(serial, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def profile_from_ai_dict(data: dict, model_name: str, vid: str = "", pid: str = "") -> KeyboardProfile:
    slug = re.sub(r"[^a-z0-9]+", "_", model_name.lower()).strip("_") or "ai_keyboard"
    pid_str = f"ai_{vid.lower()}_{pid.lower()}" if (vid and pid) else f"ai_{slug[:24]}"
    is_he = bool(data.get("is_hall_effect", False))
    form = str(data.get("form_factor") or "100%").strip()
    has_arrows = bool(data.get("has_dedicated_arrows", form != "60%"))
    default_deb = 45 if is_he else 0
    default_extra = 0.85 if is_he else (0.95 if form in ("60%", "65%", "laptop_compact") else 1.05)
    stagger = data.get("row_stagger")
    if not isinstance(stagger, list) or len(stagger) != 4:
        stagger = [0.0, 0.5, 0.75, 1.25]
    return KeyboardProfile(
        profile_id=pid_str,
        model_name=str(data.get("model_name") or model_name),
        vid=vid.upper(),
        pid=pid.upper(),
        form_factor=form,
        key_pitch_mm=float(data.get("key_pitch_mm", 19.05)),
        row_stagger=[float(x) for x in stagger],
        row_pitch_y_ratio=float(data.get("row_pitch_y_ratio", 1.0)),
        top_row_reach_factor=float(data.get("top_row_reach_factor", 0.92 if form == "60%" else 1.0)),
        is_hall_effect=is_he,
        debounce_ms=int(data.get("debounce_ms", default_deb)),
        has_dedicated_arrows=has_arrows,
        extra_key_neighbor_penalty=float(data.get("extra_key_neighbor_penalty", default_extra)),
        source="ai",
        notes=str(data.get("notes") or "由 AI 自動分析鍵盤尺寸與軸體特性產生。"),
    ).sanitized()


def detect_and_resolve_profile(
    config,
    ai_corrector=None,
    use_ai: bool = False,
    override_model_name: str = "",
    profiles_path: Optional[Path | str] = None,
) -> Tuple[Optional[DetectedKeyboard], KeyboardProfile, str]:
    """Detect connected keyboard, resolve best profile (cache -> AI -> builtin -> default), and persist."""
    devices = detect_connected_keyboards()
    top_dev = devices[0] if devices else None
    model_name = (
        override_model_name.strip()
        or (top_dev.bus_reported_name if top_dev else "")
        or (top_dev.friendly_name if top_dev else "")
        or "未知鍵盤"
    )
    vid = top_dev.vid if top_dev else ""
    pid = top_dev.pid if top_dev else ""

    saved = load_saved_profiles(profiles_path)

    # Explicit AI analysis requested
    if use_ai:
        if ai_corrector is not None and config.is_ai_ready():
            try:
                ai_data = ai_corrector.detect_keyboard_layout_sync(model_name, vid, pid)
                prof = profile_from_ai_dict(ai_data, model_name, vid=vid, pid=pid)
                save_profile(prof, profiles_path)
                return top_dev, prof, f"已透過 AI 分析「{prof.model_name}」並更新鍵位距離與磁軸防連點設定！"
            except Exception as exc:
                fallback = match_builtin_profile(top_dev, model_name) or PRESET_PROFILES["ansi_standard"]
                save_profile(fallback, profiles_path)
                return top_dev, fallback, f"AI 偵測失敗（{exc}），已改用內建設定：{fallback.model_name}"
        else:
            fallback = match_builtin_profile(top_dev, model_name) or PRESET_PROFILES["ansi_standard"]
            save_profile(fallback, profiles_path)
            return (
                top_dev,
                fallback,
                f"偵測到「{model_name}」，目前未設定 AI API Key，已自動套用內建鍵位：{fallback.model_name}（如需 AI 偵測冷門鍵盤，請至「AI 語意校正」分頁填入金鑰或啟用本機 Ollama）。",
            )

    # Check saved AI/manual profile matching current VID/PID
    if vid and pid:
        for sp in saved.values():
            if sp.vid == vid and sp.pid == pid and sp.source in ("ai", "manual"):
                return top_dev, sp, f"已載入先前儲存的鍵位設定：{sp.model_name}"

    # Match builtin DB
    builtin = match_builtin_profile(top_dev, override_model_name)
    if builtin is not None:
        save_profile(builtin, profiles_path)
        return top_dev, builtin, f"已自動偵測鍵盤：{builtin.model_name}"

    # Check saved profile by config id
    cfg_pid = getattr(config, "active_keyboard_profile_id", "") or ""
    if cfg_pid in saved:
        return top_dev, saved[cfg_pid], f"使用已儲存鍵盤設定：{saved[cfg_pid].model_name}"
    if cfg_pid in PRESET_PROFILES:
        return top_dev, PRESET_PROFILES[cfg_pid], f"使用預設鍵盤設定：{PRESET_PROFILES[cfg_pid].model_name}"

    default_prof = PRESET_PROFILES["ansi_standard"]
    return top_dev, default_prof, f"未識別特定型號（{model_name}），使用標準 ANSI 鍵位。"
