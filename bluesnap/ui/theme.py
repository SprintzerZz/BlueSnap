"""Windows 11 Fluent Dark/Light theme, native DWM rounded corners (no frosted halo), and QSS."""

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
    """Apply native Windows 11 rounded corners, crisp 1px border, and drop shadow via DWM."""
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
        border_col = ctypes.c_uint32(_hex_to_colorref(palette.border_strong))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_BORDER_COLOR,
            ctypes.byref(border_col),
            ctypes.sizeof(border_col),
        )
    except Exception:
        pass


# Backwards-compatible alias
def apply_dwm_rounded_corners(hwnd: int, dark: bool) -> None:
    apply_dwm_window_chrome(hwnd, DARK_PALETTE if dark else LIGHT_PALETTE)


@dataclass(frozen=True)
class ThemePalette:
    dark: bool
    window_bg: str
    card_bg: str
    card_hover: str
    card_connected_bg: str
    card_connected_border: str
    surface_subtle: str
    border: str
    border_strong: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    accent_soft: str
    success: str
    warning: str
    danger: str
    btn_secondary_bg: str
    btn_secondary_hover: str


DARK_PALETTE = ThemePalette(
    dark=True,
    window_bg="#1F1F1F",
    card_bg="#292929",
    card_hover="#313131",
    card_connected_bg="#1E2C3A",
    card_connected_border="#2C4F6E",
    surface_subtle="#171717",
    border="#353535",
    border_strong="#454545",
    text_primary="#F5F5F5",
    text_secondary="#B8B8B8",
    text_muted="#878787",
    accent="#60CDFF",
    accent_hover="#7CD7FF",
    accent_text="#0A1924",
    accent_soft="#1B3A52",
    success="#6CCB5F",
    warning="#F7C948",
    danger="#FF7B72",
    btn_secondary_bg="#363636",
    btn_secondary_hover="#444444",
)

LIGHT_PALETTE = ThemePalette(
    dark=False,
    window_bg="#F4F5F7",
    card_bg="#FFFFFF",
    card_hover="#F8FAFC",
    card_connected_bg="#EEF6FD",
    card_connected_border="#B7D8F4",
    surface_subtle="#E8EAEE",
    border="#E3E5E8",
    border_strong="#CFCFD4",
    text_primary="#18191C",
    text_secondary="#555A64",
    text_muted="#868C96",
    accent="#0067C0",
    accent_hover="#1677CC",
    accent_text="#FFFFFF",
    accent_soft="#DCECF9",
    success="#0F7B0F",
    warning="#C17C00",
    danger="#C42B1C",
    btn_secondary_bg="#ECEEF1",
    btn_secondary_hover="#E1E4E8",
)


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
    if level <= 45:
        return palette.warning
    return palette.success


def build_stylesheet(p: ThemePalette) -> str:
    return f"""
    QWidget {{
        font-family: "Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", sans-serif;
        color: {p.text_primary};
        font-size: 13px;
    }}
    QFrame#FlyoutRoot {{
        background-color: {p.window_bg};
        border: none;
        border-radius: 0px;
    }}
    QLabel#BrandTitle {{
        font-size: 15px;
        font-weight: 700;
        color: {p.text_primary};
    }}
    QLabel#SubtitleBadge {{
        font-size: 11px;
        font-weight: 500;
        color: {p.text_secondary};
        background-color: {p.card_bg};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 2px 9px;
    }}
    QFrame#SegmentedBar {{
        background-color: {p.surface_subtle};
        border: 1px solid {p.border};
        border-radius: 9px;
    }}
    QPushButton#TabBtn {{
        background-color: transparent;
        color: {p.text_secondary};
        border: none;
        border-radius: 7px;
        padding: 6px 12px;
        font-weight: 500;
        font-size: 12.5px;
    }}
    QPushButton#TabBtn:hover {{
        color: {p.text_primary};
    }}
    QPushButton#TabBtn[active="true"] {{
        background-color: {p.card_bg};
        color: {p.text_primary};
        font-weight: 600;
        border: 1px solid {p.border};
    }}
    QPushButton#IconBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 7px;
        color: {p.text_secondary};
        padding: 0px;
    }}
    QPushButton#IconBtn:hover {{
        background-color: {p.card_hover};
        border-color: {p.border};
        color: {p.text_primary};
    }}
    QPushButton#IconBtn[active="true"] {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border-color: {p.accent};
    }}
    QFrame#DeviceCard {{
        background-color: {p.card_bg};
        border: 1px solid {p.border};
        border-radius: 10px;
    }}
    QFrame#DeviceCard:hover {{
        background-color: {p.card_hover};
        border-color: {p.border_strong};
    }}
    QFrame#DeviceCard[connected="true"] {{
        background-color: {p.card_connected_bg};
        border: 1px solid {p.card_connected_border};
    }}
    QPushButton#PrimaryPill {{
        background-color: {p.accent};
        color: {p.accent_text};
        border: none;
        border-radius: 7px;
        padding: 5px 12px;
        font-weight: 600;
        font-size: 12px;
    }}
    QPushButton#PrimaryPill:hover {{
        background-color: {p.accent_hover};
    }}
    QPushButton#PrimaryPill:disabled {{
        background-color: {p.btn_secondary_bg};
        color: {p.text_muted};
    }}
    QPushButton#SecondaryPill {{
        background-color: {p.btn_secondary_bg};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 7px;
        padding: 5px 12px;
        font-weight: 500;
        font-size: 12px;
    }}
    QPushButton#SecondaryPill:hover {{
        background-color: {p.btn_secondary_hover};
    }}
    QPushButton#SecondaryPill:disabled {{
        color: {p.text_muted};
    }}
    QPushButton#ChipBtn {{
        background-color: {p.card_bg};
        color: {p.text_secondary};
        border: 1px solid {p.border};
        border-radius: 11px;
        padding: 3px 10px;
        font-size: 11px;
    }}
    QPushButton#ChipBtn[active="true"] {{
        background-color: {p.accent_soft};
        color: {p.accent};
        border-color: {p.accent};
        font-weight: 600;
    }}
    QFrame#AncStrip {{
        background-color: {p.surface_subtle};
        border: 1px solid {p.border};
        border-radius: 8px;
    }}
    QPushButton#AncBtn {{
        background-color: transparent;
        color: {p.text_secondary};
        border: none;
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#AncBtn:hover {{
        background-color: {p.card_hover};
        color: {p.text_primary};
    }}
    QPushButton#AncBtn[active="true"] {{
        background-color: {p.accent};
        color: {p.accent_text};
        font-weight: 600;
    }}
    QLabel#VendorTag {{
        font-size: 10px;
        font-weight: 600;
        color: {p.accent};
        background-color: {p.accent_soft};
        border-radius: 4px;
        padding: 1px 5px;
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
        width: 5px;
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
    QLabel#StatusBanner {{
        font-size: 12px;
        padding: 7px 11px;
        border-radius: 8px;
        background-color: {p.card_bg};
        border: 1px solid {p.border};
        color: {p.text_secondary};
    }}
    QLabel#StatusBanner[error="true"] {{
        border-color: {p.danger};
        color: {p.danger};
    }}
    QComboBox, QSpinBox {{
        background-color: {p.card_bg};
        border: 1px solid {p.border_strong};
        border-radius: 6px;
        padding: 4px 8px;
        color: {p.text_primary};
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.card_bg};
        border: 1px solid {p.border_strong};
        selection-background-color: {p.accent_soft};
    }}
    """
