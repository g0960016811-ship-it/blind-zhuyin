"""Candidate-bar palettes and color contrast helpers."""
from __future__ import annotations

PRESETS = {
    "midnight": ("深夜藍（預設）", "#12161F", "#F1F5F9", "#2563EB"),
    "rose": ("玫瑰粉", "#FFF0F6", "#782D53", "#C13776"),
    "dark_rose": ("莓果粉", "#35212E", "#FFE7F2", "#CA4387"),
    "mint": ("薄荷綠", "#E8F6F0", "#214E44", "#247E68"),
    "lavender": ("薰衣草紫", "#F2EDFA", "#4B346B", "#7553AF"),
    "cream": ("奶油米白", "#FFF7E9", "#564232", "#946522"),
}
CUSTOM_LABEL = "自訂背景與文字"


def valid_color(value, fallback):
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.upper()
        except ValueError:
            pass
    return fallback


def mix(first, second, amount):
    channels = [round(int(first[i:i + 2], 16) * (1 - amount) + int(second[i:i + 2], 16) * amount)
                for i in (1, 3, 5)]
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
              for channel in channels]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(first, second):
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def readable_on(background):
    return max(("#FFFFFF", "#16161D"), key=lambda text: contrast(background, text))


def palette(name="midnight", custom_bg=None, custom_text=None):
    """Return one coherent palette, including text on hover and selected chips."""
    if name == "custom":
        bg = valid_color(custom_bg, PRESETS["rose"][1])
        text = valid_color(custom_text, PRESETS["rose"][2])
        accent = text if contrast(bg, text) >= 3 else readable_on(bg)
    else:
        _, bg, text, accent = PRESETS.get(name, PRESETS["midnight"])
    dark = luminance(bg) < 0.35
    selected_text = readable_on(accent)
    warning = "#F9C65C" if dark else "#825005"
    ai = "#7955B9" if dark else "#65449D"
    ai_text = "#DCC7FF" if dark else "#5A3B86"
    dot = "#34D399" if dark else "#168258"
    colors = {
        "BG_MAIN": bg, "BG_DIVIDER": mix(bg, text, .15),
        "BG_CHIP_IDLE": mix(bg, text, .06), "BG_CHIP_BORDER": mix(bg, text, .17),
        "BG_CHIP_HOVER": mix(bg, text, .12), "BG_CHIP_HOVER_BORDER": mix(bg, text, .30),
        "BG_CHIP_SEL": accent, "BG_CHIP_SEL_BORDER": mix(accent, selected_text, .25),
        "BG_CHIP_AI": ai, "BG_CHIP_AI_BORDER": mix(ai, readable_on(ai), .25),
        "BG_BADGE_WARN": mix(bg, warning, .10), "BG_BADGE_WARN_BORDER": mix(bg, warning, .32),
        "BG_BADGE_SEL": mix(bg, accent, .12), "BG_BADGE_SEL_BORDER": mix(bg, accent, .55),
        "BG_BADGE_AI": mix(bg, ai, .16), "BG_BADGE_AI_BORDER": mix(bg, ai, .45),
        "FG_TEXT": text, "FG_BPMF": text, "FG_ACCENT": dot,
        "FG_MUTED": mix(bg, text, .68), "FG_IDX_IDLE": mix(bg, text, .76),
        "FG_IDX_SEL": selected_text, "FG_WARN": warning, "FG_SEL_TEXT": text,
        "FG_AI_TEXT": ai_text, "FG_SELECTED": selected_text, "FG_AI_SELECTED": readable_on(ai),
        "FG_HOVER": text,
    }
    if name == "midnight" or name not in PRESETS and name != "custom":
        colors.update({
            "BG_DIVIDER": "#1F2636", "BG_CHIP_IDLE": "#191F2D", "BG_CHIP_BORDER": "#232B3D",
            "BG_CHIP_HOVER": "#222A3B", "BG_CHIP_HOVER_BORDER": "#334155",
            "BG_CHIP_SEL_BORDER": "#4F8BFF", "BG_CHIP_AI": "#4F46E5", "BG_CHIP_AI_BORDER": "#818CF8",
            "BG_BADGE_WARN": "#2C2213", "BG_BADGE_WARN_BORDER": "#4D3A1A",
            "BG_BADGE_SEL": "#172554", "BG_BADGE_SEL_BORDER": "#2563EB",
            "BG_BADGE_AI": "#252046", "BG_BADGE_AI_BORDER": "#4338CA",
            "FG_BPMF": "#E2E8F0", "FG_IDX_IDLE": "#9AA9BD", "FG_IDX_SEL": "#BFDBFE",
            "FG_WARN": "#FBBF24", "FG_SEL_TEXT": "#93C5FD", "FG_AI_TEXT": "#C4B5FD",
            "FG_SELECTED": "#FFFFFF", "FG_AI_SELECTED": "#FFFFFF", "FG_HOVER": "#FFFFFF",
        })
    return colors
