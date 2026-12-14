//! Lightweight bilingual i18n support (Simplified Chinese & English) for BlueSnap backend & tray.

use windows::Win32::Globalization::GetUserDefaultUILanguage;

pub const LANG_ZH: &str = "zh";
pub const LANG_EN: &str = "en";

/// Detect Windows UI language (returns "zh" for Chinese locales, otherwise "en").
pub fn detect_system_language() -> &'static str {
    let lang_id = unsafe { GetUserDefaultUILanguage() };
    // Primary language ID 0x04 = LANG_CHINESE
    if (lang_id & 0x03FF) == 0x04 {
        LANG_ZH
    } else {
        LANG_EN
    }
}

/// Resolve config mode ("system" | "zh" | "en") into concrete "zh" or "en".
pub fn resolve_language(mode: &str) -> &'static str {
    match mode {
        "zh" => LANG_ZH,
        "en" => LANG_EN,
        _ => detect_system_language(),
    }
}

pub fn tr(key: &str, lang: &str) -> &'static str {
    let is_en = lang == LANG_EN;
    match (key, is_en) {
        ("case_short", false) => "盒",
        ("case_short", true) => "Case",
        ("tray_bt_off", false) => "BlueSnap · 蓝牙已关闭",
        ("tray_bt_off", true) => "BlueSnap · Bluetooth off",
        ("tray_none", false) => "当前无已连接设备",
        ("tray_none", true) => "No connected devices",
        ("tray_open", false) => "打开 BlueSnap",
        ("tray_open", true) => "Open BlueSnap",
        ("tray_scan", false) => "扫描附近设备",
        ("tray_scan", true) => "Scan nearby devices",
        ("tray_turn_off", false) => "关闭蓝牙",
        ("tray_turn_off", true) => "Turn off Bluetooth",
        ("tray_turn_on", false) => "开启蓝牙",
        ("tray_turn_on", true) => "Turn on Bluetooth",
        ("tray_refresh", false) => "立即刷新电量与状态",
        ("tray_refresh", true) => "Refresh devices & battery",
        ("tray_autostart", false) => "开机静默自启动",
        ("tray_autostart", true) => "Launch at startup",
        ("tray_quit", false) => "退出 BlueSnap",
        ("tray_quit", true) => "Quit BlueSnap",
        ("bt_on", false) => "蓝牙已开启",
        ("bt_on", true) => "Bluetooth on",
        ("bt_off", false) => "蓝牙已关闭",
        ("bt_off", true) => "Bluetooth off",
        ("bt_toggle_err", false) => "切换蓝牙开关失败，请检查适配器状态",
        ("bt_toggle_err", true) => "Failed to toggle Bluetooth radio",
        ("msg_autostart_on", false) => "已开启开机静默自启动",
        ("msg_autostart_on", true) => "Launch at startup enabled",
        ("msg_autostart_off", false) => "已关闭开机自启动",
        ("msg_autostart_off", true) => "Launch at startup disabled",
        ("msg_autostart_err", false) => "写入自启动注册表失败，请检查权限",
        ("msg_autostart_err", true) => "Failed to update Windows startup registry",
        ("low_bat_title", false) => "BlueSnap 低电量提醒",
        ("low_bat_title", true) => "BlueSnap Low Battery",
        _ => "",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_resolve_language() {
        assert_eq!(resolve_language("zh"), "zh");
        assert_eq!(resolve_language("en"), "en");
        assert!(matches!(resolve_language("system"), "zh" | "en"));
        assert_eq!(tr("tray_open", "en"), "Open BlueSnap");
        assert_eq!(tr("tray_open", "zh"), "打开 BlueSnap");
    }
}
