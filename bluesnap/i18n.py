"""Lightweight bilingual i18n support (Simplified Chinese & English) for BlueSnap."""

from __future__ import annotations

import ctypes
import locale
from typing import Any

LANG_ZH = "zh"
LANG_EN = "en"


def detect_system_language() -> str:
    """Detect Windows UI language (returns 'zh' for Chinese locales, otherwise 'en')."""
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        # Primary language ID 0x04 = LANG_CHINESE
        if (lang_id & 0x3FF) == 0x04:
            return LANG_ZH
        return LANG_EN
    except Exception:
        loc = (locale.getlocale()[0] or "").lower()
        return LANG_ZH if loc.startswith("zh") else LANG_EN


def resolve_language(mode: str) -> str:
    """Resolve config mode ('system' | 'zh' | 'en') into concrete 'zh' or 'en'."""
    if mode == LANG_ZH:
        return LANG_ZH
    if mode == LANG_EN:
        return LANG_EN
    return detect_system_language()


STRINGS: dict[str, dict[str, str]] = {
    LANG_ZH: {
        # Header & Tabs
        "loading": "正在读取",
        "connected_count": "{n} 已连接",
        "not_connected": "未连接",
        "tab_paired": "已配对 ({n})",
        "tab_paired_plain": "已配对",
        "tab_nearby": "附近设备",
        "tip_refresh": "刷新设备与电量",
        "tip_pin": "固定浮窗",
        "tip_settings": "设置",
        "tip_radio": "蓝牙开关",
        "tip_pinned": "已置顶",
        "tip_more": "更多操作",
        # Footer
        "bt_on": "蓝牙已开启",
        "bt_off": "蓝牙已关闭",
        "sys_settings": "系统设置",
        # Paired list & Device cards
        "section_disconnected": "未连接 ({n})",
        "empty_paired": "未找到已配对设备\n切换到「附近设备」扫描配对",
        "status_connected": "已连接",
        "status_connecting": "正在连接",
        "status_disconnecting": "正在断开",
        "status_disconnected": "未连接",
        "btn_connect": "连接",
        "btn_disconnect": "断开",
        "btn_connecting": "连接中",
        "btn_disconnecting": "断开中",
        "btn_pair": "配对",
        "case_short": "盒",
        "battery_tip": "电量 {text}",
        "charging": "充电中",
        "signal_unknown": "信号未知",
        # ANC Modes
        "anc_balanced": "均衡降噪",
        "anc_light": "轻度降噪",
        "anc_on": "降噪",
        "anc_aware": "通透",
        "anc_off": "关闭",
        # Card context menu
        "menu_unpin": "取消置顶",
        "menu_pin": "置顶到顶部",
        "menu_tray_auto": "托盘图标恢复自动显示电量",
        "menu_tray_pin": "托盘优先显示此设备电量",
        "menu_unpair": "取消配对",
        # Scan page
        "scan_start": "扫描设备",
        "scan_stop": "停止扫描",
        "scan_rescan": "重新扫描",
        "scan_hide_unnamed": "隐藏无名设备",
        "scan_scanning": "扫描中",
        "scan_count_hidden": "{shown} 台 · 隐藏 {hidden}",
        "scan_count": "{total} 台",
        "empty_scanning": "正在扫描附近的蓝牙设备",
        "empty_scan_idle": "点击「扫描设备」搜索附近可配对的蓝牙设备",
        # Settings page
        "set_autostart_title": "开机静默自启动",
        "set_autostart_desc": "登录 Windows 后自动常驻托盘监控电量",
        "set_theme_title": "外观主题",
        "set_theme_desc": "跟随系统或手动固定深浅外观",
        "theme_system": "系统",
        "theme_dark": "深色",
        "theme_light": "浅色",
        "set_lang_title": "界面语言",
        "set_lang_desc": "实时切换简体中文或英文界面",
        "lang_system": "自动",
        "lang_zh": "中文",
        "lang_en": "EN",
        "set_audio_title": "自动切换音频输出",
        "set_audio_desc": "耳机连接后设为 Windows 默认播放设备",
        "set_lowbat_title": "低电量通知",
        "set_lowbat_desc": "已连接设备低于阈值时弹出系统提醒",
        "set_threshold_title": "低电量阈值",
        "set_threshold_desc": "低于此电量时标红并触发提醒",
        "btn_back": "返回设备列表",
        # Status banners
        "msg_refreshing": "正在刷新设备状态与电量",
        "msg_autostart_on": "已开启开机静默自启动",
        "msg_autostart_off": "已关闭开机自启动",
        "msg_autostart_err": "写入自启动注册表失败，请检查权限",
        # Tray
        "tray_bt_off": "BlueSnap · 蓝牙已关闭",
        "tray_none": "当前无已连接设备",
        "tray_open": "打开 BlueSnap",
        "tray_scan": "扫描附近设备",
        "tray_turn_off": "关闭蓝牙",
        "tray_turn_on": "开启蓝牙",
        "tray_refresh": "立即刷新电量与状态",
        "tray_autostart": "开机静默自启动",
        "tray_quit": "退出 BlueSnap",
        "low_bat_title": "BlueSnap 低电量提醒",
        "low_bat_body": "{name} 剩余电量 {level}%，请及时充电。",
    },
    LANG_EN: {
        # Header & Tabs
        "loading": "Loading",
        "connected_count": "{n} connected",
        "not_connected": "Idle",
        "tab_paired": "Paired ({n})",
        "tab_paired_plain": "Paired",
        "tab_nearby": "Nearby",
        "tip_refresh": "Refresh devices & battery",
        "tip_pin": "Pin flyout",
        "tip_settings": "Settings",
        "tip_radio": "Bluetooth power",
        "tip_pinned": "Pinned",
        "tip_more": "More actions",
        # Footer
        "bt_on": "Bluetooth on",
        "bt_off": "Bluetooth off",
        "sys_settings": "System settings",
        # Paired list & Device cards
        "section_disconnected": "Disconnected ({n})",
        "empty_paired": "No paired devices found\nSwitch to Nearby to scan and pair",
        "status_connected": "Connected",
        "status_connecting": "Connecting",
        "status_disconnecting": "Disconnecting",
        "status_disconnected": "Not connected",
        "btn_connect": "Connect",
        "btn_disconnect": "Disconnect",
        "btn_connecting": "Wait",
        "btn_disconnecting": "Wait",
        "btn_pair": "Pair",
        "case_short": "Case",
        "battery_tip": "Battery {text}",
        "charging": "Charging",
        "signal_unknown": "Signal unknown",
        # ANC Modes
        "anc_balanced": "Balanced",
        "anc_light": "Light ANC",
        "anc_on": "ANC",
        "anc_aware": "Aware",
        "anc_off": "Off",
        # Card context menu
        "menu_unpin": "Unpin",
        "menu_pin": "Pin to top",
        "menu_tray_auto": "Tray icon: auto-select battery",
        "menu_tray_pin": "Show this device on tray icon",
        "menu_unpair": "Remove device",
        # Scan page
        "scan_start": "Scan",
        "scan_stop": "Stop",
        "scan_rescan": "Rescan",
        "scan_hide_unnamed": "Hide unnamed",
        "scan_scanning": "Scanning",
        "scan_count_hidden": "{shown} shown · {hidden} hidden",
        "scan_count": "{total} found",
        "empty_scanning": "Scanning for nearby Bluetooth devices",
        "empty_scan_idle": "Click Scan to discover nearby Bluetooth devices",
        # Settings page
        "set_autostart_title": "Launch at startup",
        "set_autostart_desc": "Start silently in the system tray at Windows sign-in",
        "set_theme_title": "Appearance",
        "set_theme_desc": "System, dark, or light theme",
        "theme_system": "Auto",
        "theme_dark": "Dark",
        "theme_light": "Light",
        "set_lang_title": "Language",
        "set_lang_desc": "Switch Chinese & English live",
        "lang_system": "Auto",
        "lang_zh": "中文",
        "lang_en": "EN",
        "set_audio_title": "Auto-switch audio output",
        "set_audio_desc": "Set headphones as default playback device on connect",
        "set_lowbat_title": "Low battery alert",
        "set_lowbat_desc": "Show a notification when connected battery drops low",
        "set_threshold_title": "Alert threshold",
        "set_threshold_desc": "Highlight red and notify below this level",
        "btn_back": "Back to devices",
        # Status banners
        "msg_refreshing": "Refreshing devices and battery levels",
        "msg_autostart_on": "Launch at startup enabled",
        "msg_autostart_off": "Launch at startup disabled",
        "msg_autostart_err": "Failed to update Windows startup registry",
        # Tray
        "tray_bt_off": "BlueSnap · Bluetooth off",
        "tray_none": "No connected devices",
        "tray_open": "Open BlueSnap",
        "tray_scan": "Scan nearby devices",
        "tray_turn_off": "Turn off Bluetooth",
        "tray_turn_on": "Turn on Bluetooth",
        "tray_refresh": "Refresh devices & battery",
        "tray_autostart": "Launch at startup",
        "tray_quit": "Quit BlueSnap",
        "low_bat_title": "BlueSnap Low Battery",
        "low_bat_body": "{name} is at {level}%. Consider charging soon.",
    },
}


def tr(key: str, lang: str = LANG_ZH, **kwargs: Any) -> str:
    """Translate `key` for concrete language ('zh' or 'en') with optional formatting."""
    table = STRINGS.get(lang, STRINGS[LANG_ZH])
    template = table.get(key, STRINGS[LANG_ZH].get(key, key))
    return template.format(**kwargs) if kwargs else template
