"""BlueSnap Graphite Precision Theme (unslop-crafted Dark/Light ramp, native DWM chrome, nested radii)."""

from __future__ import annotations

import ctypes
import winreg
from dataclasses import dataclass


def is_windows_light_theme() -> bool:
    """Read Windows AppsUseLightTheme from registry (defaults to Dark if unavailable)."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(val)
    except OSError:
        return False


def _hex_to_colorref(hex_color: str) -> int:
    """Convert '#RRGGBB' into Win32 COLORREF (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_dwm_window_chrome(hwnd: int, palette: "ThemePalette") -> None:
    """Apply native Windows 11 rounded corners, crisp 1px border, and shadow via DWM."""
    try:
        dwmapi = ctypes.windll.dwmapi
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWA_BORDER_COLOR = 34
        DWMWCP_ROUND = 2

        dark_val = ctypes.c_int(1 if palette.dark else 0)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark_val),
            ctypes.sizeof(dark_val),
        )
        corner = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(corner),
            ctypes.sizeof(corner),
        )
        border_col = ctypes.c_uint32(_hex_to_colorref(palette.dwm_border))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_BORDER_COLOR,
            ctypes.byref(border_col),
            ctypes.sizeof(border_col),
        )
    except Exception:
        pass


def apply_dwm_rounded_corners(hwnd: int, dark: bool) -> None:
    apply_dwm_window_chrome(hwnd, DARK_PALETTE if dark else LIGHT_PALETTE)


@dataclass(frozen=True)
class ThemePalette:
    dark: bool
    # Neutral graphite surface ramp (deepest -> window -> card -> connected -> raised)
    surface_recessed: str
    window_bg: str
    card_bg: str
    card_hover: str
    card_connected_bg: str
    raised_bg: str
    raised_hover: str
    # Quiet hairline borders (~8% primary text)
    border: str
    border_strong: str
    dwm_border: str
    # Exactly three text roles
    text_primary: str
    text_secondary: str
    text_muted: str
    # Primary neutral action (off-white on dark, charcoal on light)
    primary_btn_bg: str
    primary_btn_hover: str
    primary_btn_text: str
    # Single restrained accent (studio cobalt/sky — used sparingly)
    accent: str
    accent_hover: str
    accent_text: str
    # Toned semantic colors (only for real meaning: live LED, battery health, error)
    success: str
    warning: str
    danger: str
    # Backwards-compatible aliases
    surface_subtle: str
    accent_soft: str
    card_connected_border: str
    btn_secondary_bg: str
    btn_secondary_hover: str


DARK_PALETTE = ThemePalette(
    dark=True,
    surface_recessed="#0F0F10",
    window_bg="#141415",
    card_bg="#19191B",
    card_hover="#1F1F22",
    card_connected_bg="#1F1F22",
    raised_bg="#26262A",
    raised_hover="#2F2F34",
    border="rgba(237, 237, 237, 0.08)",
    border_strong="rgba(237, 237, 237, 0.14)",
    dwm_border="#2B2B2E",
    text_primary="#EDEDED",
    text_secondary="#A1A1A6",
    text_muted="#7E7E85",
    primary_btn_bg="#EDEDED",
    primary_btn_hover="#FFFFFF",
    primary_btn_text="#141415",
    accent="#38BDF8",
    accent_hover="#56C9FA",
    accent_text="#09151E",
    success="#4CC38A",
    warning="#E5A93B",
    danger="#E5484D",
    surface_subtle="#0F0F10",
    accent_soft="#1B2A36",
    card_connected_border="rgba(237, 237, 237, 0.14)",
    btn_secondary_bg="#26262A",
    btn_secondary_hover="#2F2F34",
)

LIGHT_PALETTE = ThemePalette(
    dark=False,
    surface_recessed="#EFEFF1",
    window_bg="#FAFAFA",
    card_bg="#FFFFFF",
    card_hover="#F7F7F9",
    card_connected_bg="#FFFFFF",
    raised_bg="#F2F2F4",
    raised_hover="#E8E8EC",
    border="rgba(23, 23, 23, 0.08)",
    border_strong="rgba(23, 23, 23, 0.15)",
    dwm_border="#D8D8DC",
    text_primary="#171717",
    text_secondary="#525252",
    text_muted="#737373",
    primary_btn_bg="#171717",
    primary_btn_hover="#2C2C2C",
    primary_btn_text="#FFFFFF",
    accent="#0284C7",
    accent_hover="#0369A1",
    accent_text="#FFFFFF",
    success="#16A34A",
    warning="#C17C00",
    danger="#DC2626",
    surface_subtle="#EFEFF1",
    accent_soft="#E0F2FE",
    card_connected_border="rgba(23, 23, 23, 0.15)",
    btn_secondary_bg="#F2F2F4",
    btn_secondary_hover="#E8E8EC",
)

UI_FONT_STACK = '"Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", sans-serif'
MONO_FONT_STACK = '"Cascadia Mono", "JetBrains Mono", "Consolas", monospace'


def current_palette(theme_mode: str = "system") -> ThemePalette:
    if theme_mode == "dark":
        return DARK_PALETTE
    if theme_mode == "light":
        return LIGHT_PALETTE
    return LIGHT_PALETTE if is_windows_light_theme() else DARK_PALETTE


def battery_color(level: int | None, palette: ThemePalette) -> str:
    if level is None:
        return palette.text_muted
    if level <= 20:
        return palette.danger
    if level <= 40:
        return palette.warning
    return palette.success


def build_stylesheet(p: ThemePalette) -> str:
    return f"""
    QWidget {{
        font-family: {UI_FONT_STACK};
        color: {p.text_primary};
        font-size: 13px;
        font-weight: 400;
    }}
    QFrame#FlyoutRoot {{
        background-color: {p.window_bg};
        border: none;
        border-radius: 0px;
    }}
    QLabel#BrandTitle {{
        font-size: 16px;
        font-weight: 600;
        color: {p.text_primary};
    }}
    QLabel#LiveMeta {{
        font-family: {MONO_FONT_STACK};
        font-size: 12px;
        font-weight: 400;
        color: {p.text_secondary};
    }}
    QLabel#SectionLabel {{
        font-size: 12px;
        font-weight: 500;
        color: {p.text_muted};
        padding-left: 2px;
    }}
    QFrame#SegmentedBar {{
        background-color: {p.surface_recessed};
        border: 1px solid {p.border};
        border-radius: 8px;
    }}
    QPushButton#TabBtn {{
        background-color: transparent;
        color: {p.text_muted};
        border: none;
        border-radius: 6px;
        padding: 4px 12px;
        font-weight: 500;
        font-size: 13px;
    }}
    QPushButton#TabBtn:hover {{
        color: {p.text_primary};
    }}
    QPushButton#TabBtn[active="true"] {{
        background-color: {p.raised_bg};
        color: {p.text_primary};
        border: 1px solid {p.border};
    }}
    QPushButton#IconBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        color: {p.text_secondary};
        padding: 0px;
    }}
    QPushButton#IconBtn:hover {{
        background-color: {p.raised_bg};
        border-color: {p.border};
        color: {p.text_primary};
    }}
    QPushButton#IconBtn[active="true"] {{
        background-color: {p.raised_bg};
        border-color: {p.border_strong};
        color: {p.accent};
    }}
    QFrame#DeviceCard {{
        background-color: {p.card_bg};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QFrame#DeviceCard:hover {{
        background-color: {p.card_hover};
        border-color: {p.border_strong};
    }}
    QFrame#DeviceCard[connected="true"] {{
        background-color: {p.card_connected_bg};
        border: 1px solid {p.card_connected_border};
    }}
    QFrame#BatteryDeck {{
        background-color: {p.surface_recessed};
        border: 1px solid {p.border};
        border-radius: 8px;
    }}
    QPushButton#PrimaryPill {{
        background-color: {p.primary_btn_bg};
        color: {p.primary_btn_text};
        border: none;
        border-radius: 8px;
        padding: 0px 12px;
        font-weight: 500;
        font-size: 12px;
    }}
    QPushButton#PrimaryPill:hover {{
        background-color: {p.primary_btn_hover};
    }}
    QPushButton#PrimaryPill:disabled {{
        background-color: {p.raised_bg};
        color: {p.text_muted};
    }}
    QPushButton#SecondaryPill {{
        background-color: {p.raised_bg};
        color: {p.text_secondary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 0px 12px;
        font-weight: 500;
        font-size: 12px;
    }}
    QPushButton#SecondaryPill:hover {{
        background-color: {p.raised_hover};
        color: {p.text_primary};
        border-color: {p.border_strong};
    }}
    QPushButton#SecondaryPill:disabled {{
        color: {p.text_muted};
    }}
    QPushButton#ChipBtn {{
        background-color: {p.card_bg};
        color: {p.text_secondary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 4px 12px;
        font-size: 12px;
        font-weight: 400;
    }}
    QPushButton#ChipBtn:hover {{
        background-color: {p.raised_bg};
        color: {p.text_primary};
        border-color: {p.border_strong};
    }}
    QPushButton#ChipBtn[active="true"] {{
        background-color: {p.primary_btn_bg};
        color: {p.primary_btn_text};
        border: 1px solid {p.primary_btn_bg};
        font-weight: 500;
    }}
    QPushButton#ChipBtn[active="true"]:hover {{
        background-color: {p.primary_btn_hover};
        color: {p.primary_btn_text};
        border-color: {p.primary_btn_hover};
    }}
    QFrame#AncStrip {{
        background-color: {p.surface_recessed};
        border: 1px solid {p.border};
        border-radius: 8px;
    }}
    QPushButton#AncBtn {{
        background-color: transparent;
        color: {p.text_muted};
        border: none;
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#AncBtn:hover {{
        color: {p.text_primary};
        background-color: {p.raised_bg};
    }}
    QPushButton#AncBtn[active="true"] {{
        background-color: {p.primary_btn_bg};
        color: {p.primary_btn_text};
        font-weight: 500;
    }}
    QLabel#MonoMeta {{
        font-family: {MONO_FONT_STACK};
        font-size: 11px;
        font-weight: 400;
        color: {p.text_muted};
    }}
    QPushButton#FooterLink {{
        background-color: transparent;
        border: none;
        border-radius: 6px;
        color: {p.text_muted};
        font-size: 12px;
        padding: 4px 8px;
    }}
    QPushButton#FooterLink:hover {{
        color: {p.text_primary};
        background-color: {p.raised_bg};
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 4px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: {p.border_strong};
        border-radius: 2px;
        min-height: 28px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    QLabel#StatusBanner {{
        font-size: 12px;
        padding: 8px 12px;
        border-radius: 8px;
        background-color: {p.card_bg};
        border: 1px solid {p.border_strong};
        color: {p.text_secondary};
    }}
    QLabel#StatusBanner[error="true"] {{
        border-color: {p.danger};
        color: {p.danger};
    }}
    QMenu {{
        background-color: {p.card_bg};
        border: 1px solid {p.border_strong};
        border-radius: 8px;
        padding: 4px;
        color: {p.text_primary};
        font-size: 12.5px;
    }}
    QMenu::item {{
        padding: 6px 12px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: {p.raised_bg};
        color: {p.text_primary};
    }}
    QMenu::separator {{
        height: 1px;
        background: {p.border};
        margin: 4px 8px;
    }}
    QFrame#StepperBox {{
        background-color: {p.surface_recessed};
        border: 1px solid {p.border};
        border-radius: 8px;
    }}
    QPushButton#StepperBtn {{
        background-color: transparent;
        border: none;
        border-radius: 6px;
        color: {p.text_secondary};
        font-size: 14px;
        font-weight: 500;
        padding: 0px;
    }}
    QPushButton#StepperBtn:hover {{
        background-color: {p.raised_bg};
        color: {p.text_primary};
    }}
    QPushButton#StepperBtn:disabled {{
        color: {p.text_muted};
    }}
    QLabel#StepperValue {{
        font-family: {MONO_FONT_STACK};
        font-size: 12px;
        font-weight: 500;
        color: {p.text_primary};
    }}
    """
