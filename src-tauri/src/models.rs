//! Core data models, MAC normalization, and device category inference for BlueSnap.

use serde::{Deserialize, Serialize};
use std::time::{SystemTime, UNIX_EPOCH};

pub fn now_epoch_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

/// Normalize any Bluetooth MAC address string or 48-bit integer into uppercase 12-hex form.
pub fn normalize_mac(raw: &str) -> String {
    raw.chars()
        .filter(|c| c.is_ascii_hexdigit())
        .collect::<String>()
        .to_ascii_uppercase()
}

pub fn normalize_mac_u64(addr: u64) -> String {
    format!("{:012X}", addr & 0xFFFF_FFFF_FFFF)
}

pub fn mac_to_u64(mac: &str) -> Option<u64> {
    let clean = normalize_mac(mac);
    if clean.len() != 12 {
        return None;
    }
    u64::from_str_radix(&clean, 16).ok()
}

pub fn format_mac(mac: &str) -> String {
    let clean = normalize_mac(mac);
    if clean.len() == 12 {
        format!(
            "{}:{}:{}:{}:{}:{}",
            &clean[0..2],
            &clean[2..4],
            &clean[4..6],
            &clean[6..8],
            &clean[8..10],
            &clean[10..12]
        )
    } else {
        mac.to_string()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum DeviceProtocol {
    #[default]
    Classic,
    Ble,
    Dual,
    Hid24g,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum DeviceCategory {
    Headphones,
    Earbuds,
    Speaker,
    Mouse,
    Keyboard,
    Gamepad,
    Phone,
    Wearable,
    #[default]
    Other,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum ConnectionState {
    #[default]
    Disconnected,
    Connecting,
    Connected,
    Disconnecting,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum AncMode {
    #[default]
    Unknown,
    Off,
    Anc,
    AncLight,
    Transparency,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum BatterySource {
    #[default]
    Unknown,
    Pnp,
    Gatt,
    Adv,
    VendorSpp,
    Hid24g,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BatteryInfo {
    pub level: Option<u8>,
    pub left: Option<u8>,
    pub right: Option<u8>,
    pub case: Option<u8>,
    pub is_charging: bool,
    pub left_charging: bool,
    pub right_charging: bool,
    pub case_charging: bool,
    pub source: BatterySource,
    pub protocol_label: String,
    pub model_hint: String,
    pub updated_at: f64,
}

impl Default for BatteryInfo {
    fn default() -> Self {
        Self {
            level: None,
            left: None,
            right: None,
            case: None,
            is_charging: false,
            left_charging: false,
            right_charging: false,
            case_charging: false,
            source: BatterySource::Unknown,
            protocol_label: String::new(),
            model_hint: String::new(),
            updated_at: now_epoch_secs(),
        }
    }
}

impl BatteryInfo {
    pub fn primary_level(&self) -> Option<u8> {
        if let Some(lvl) = self.level {
            return Some(lvl.min(100));
        }
        let ear_levels: Vec<u8> = [self.left, self.right].into_iter().flatten().collect();
        if !ear_levels.is_empty() {
            return ear_levels.into_iter().min().map(|v| v.min(100));
        }
        self.case.map(|c| c.min(100))
    }

    pub fn has_tws_detail(&self) -> bool {
        self.left.is_some() || self.right.is_some() || self.case.is_some()
    }

    pub fn format_short(&self, case_label: &str) -> String {
        if self.has_tws_detail() {
            let mut parts = Vec::new();
            if let Some(l) = self.left {
                let bolt = if self.left_charging { "⚡" } else { "" };
                parts.push(format!("L {}%{}", l, bolt));
            }
            if let Some(r) = self.right {
                let bolt = if self.right_charging { "⚡" } else { "" };
                parts.push(format!("R {}%{}", r, bolt));
            }
            if let Some(c) = self.case {
                let bolt = if self.case_charging { "⚡" } else { "" };
                parts.push(format!("{} {}%{}", case_label, c, bolt));
            }
            return parts.join(" · ");
        }
        if let Some(lvl) = self.primary_level() {
            let bolt = if self.is_charging { "⚡" } else { "" };
            return format!("{}%{}", lvl, bolt);
        }
        String::new()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BluetoothDeviceInfo {
    pub address: String,
    pub formatted_mac: String,
    pub name: String,
    pub protocol: DeviceProtocol,
    pub category: DeviceCategory,
    pub state: ConnectionState,
    pub is_paired: bool,
    pub is_audio: bool,
    pub device_id: String,
    pub ble_device_id: String,
    pub pnp_instance_id: String,
    pub audio_endpoint_id: String,
    pub battery: Option<BatteryInfo>,
    pub vendor_protocol: String,
    pub vendor_label: String,
    pub anc_mode: AncMode,
    pub supports_anc: bool,
    pub supported_anc_modes: Vec<AncMode>,
    pub rssi: Option<i32>,
    pub last_seen: f64,
}

impl BluetoothDeviceInfo {
    pub fn new(address: String, name: String) -> Self {
        let clean = normalize_mac(&address);
        let formatted = format_mac(&clean);
        Self {
            address: clean,
            formatted_mac: formatted,
            name,
            protocol: DeviceProtocol::Classic,
            category: DeviceCategory::Other,
            state: ConnectionState::Disconnected,
            is_paired: true,
            is_audio: false,
            device_id: String::new(),
            ble_device_id: String::new(),
            pnp_instance_id: String::new(),
            audio_endpoint_id: String::new(),
            battery: None,
            vendor_protocol: String::new(),
            vendor_label: String::new(),
            anc_mode: AncMode::Unknown,
            supports_anc: false,
            supported_anc_modes: vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
            rssi: None,
            last_seen: now_epoch_secs(),
        }
    }

    pub fn is_connected(&self) -> bool {
        self.state == ConnectionState::Connected
    }

    pub fn is_24g(&self) -> bool {
        self.protocol == DeviceProtocol::Hid24g
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiscoveredDevice {
    pub address: String,
    pub formatted_mac: String,
    pub name: String,
    pub protocol: DeviceProtocol,
    pub rssi: Option<i32>,
    pub is_connectable: bool,
    pub is_paired: bool,
    pub is_unnamed: bool,
    pub device_id: String,
    pub category: DeviceCategory,
    pub battery_hint: Option<BatteryInfo>,
    pub manufacturer_id: Option<u16>,
    pub last_seen: f64,
}

impl DiscoveredDevice {
    pub fn compute_is_unnamed(name: &str, address: &str) -> bool {
        let trimmed = name.trim();
        if trimmed.is_empty() {
            return true;
        }
        let cleaned = normalize_mac(trimmed);
        let addr_clean = normalize_mac(address);
        cleaned == addr_clean || trimmed.eq_ignore_ascii_case("unknown")
    }
}

/// Infer a clean hardware icon category from device name, audio flag, AEP categories, and CoD.
pub fn infer_category(
    name: &str,
    is_audio: bool,
    aep_categories: &[String],
    cod: Option<u32>,
) -> DeviceCategory {
    let low = name.to_ascii_lowercase();

    // 1. Earbuds keywords take priority over generic Audio.Headphone
    const EARBUD_HINTS: &[&str] = &[
        "airpods", "freebuds", "earbuds", "buds", "wf-", "pods", "freeclip", "linkbuds", "encos",
        "ear (", "ear ", "tws", "dots", "liberty",
    ];
    if EARBUD_HINTS.iter().any(|k| low.contains(k)) && !low.contains("max") {
        return DeviceCategory::Earbuds;
    }

    // 2. Explicit AEP categories from Windows
    for cat in aep_categories {
        let c = cat.to_ascii_lowercase();
        if c.contains("mouse") {
            return DeviceCategory::Mouse;
        }
        if c.contains("keyboard") {
            return DeviceCategory::Keyboard;
        }
        if c.contains("gaming") || c.contains("gamepad") || c.contains("controller") {
            return DeviceCategory::Gamepad;
        }
        if c.contains("speaker") {
            return DeviceCategory::Speaker;
        }
        if c.contains("headphone") || c.contains("headset") || c.contains("audio") {
            return DeviceCategory::Headphones;
        }
        if c.contains("phone") {
            return DeviceCategory::Phone;
        }
        if c.contains("watch") || c.contains("wearable") {
            return DeviceCategory::Wearable;
        }
    }

    // 3. Name heuristics
    if ["mouse", "mx master", "mx anywhere", "pebble", "g pro", "deathadder", "basilisk", "viper"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Mouse;
    }
    if ["keyboard", "keychron", "hhkb", "nuphy", "k380", "mx keys", "magic keyboard"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Keyboard;
    }
    if ["xbox", "dualsense", "dualshock", "wireless controller", "pro controller", "gamepad", "8bitdo"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Gamepad;
    }
    if ["speaker", "soundlink", "jbl ", "homepod", "marshall", "b&o", "harman", "soundcore motion"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Speaker;
    }
    if ["headphone", "headset", "wh-", "qc35", "qc45", "qc ultra", "quietcomfort", "nc700", "airpods max", "studio", "solo", "bose", "xm3", "xm4", "xm5", "ult wear"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Headphones;
    }
    if ["iphone", "galaxy s", "pixel ", "xiaomi", "huawei p", "mate ", "oneplus", "phone"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Phone;
    }
    if ["watch", "band", "garmin", "fitbit", "mi band"]
        .iter()
        .any(|k| low.contains(k))
    {
        return DeviceCategory::Wearable;
    }

    // 4. Classic Bluetooth Class of Device (CoD)
    if let Some(c) = cod {
        let major = (c >> 8) & 0x1F;
        let minor = (c >> 2) & 0x3F;
        if major == 0x04 {
            // Audio/Video
            if minor == 0x05 || minor == 0x06 {
                return DeviceCategory::Speaker;
            }
            return DeviceCategory::Headphones;
        }
        if major == 0x05 {
            // Peripheral
            if (minor & 0x20) != 0 {
                return DeviceCategory::Mouse;
            }
            if (minor & 0x10) != 0 {
                return DeviceCategory::Keyboard;
            }
            if (minor & 0x03) == 0x01 || (minor & 0x03) == 0x02 {
                return DeviceCategory::Gamepad;
            }
        }
        if major == 0x02 {
            return DeviceCategory::Phone;
        }
        if major == 0x07 {
            return DeviceCategory::Wearable;
        }
    }

    if is_audio {
        return DeviceCategory::Headphones;
    }
    DeviceCategory::Other
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_normalize_mac_variants() {
        assert_eq!(normalize_mac("aa:bb:cc:dd:ee:ff"), "AABBCCDDEEFF");
        assert_eq!(normalize_mac("11-22-33-44-55-66"), "112233445566");
        assert_eq!(normalize_mac_u64(0xAABBCCDDEEFF), "AABBCCDDEEFF");
        assert_eq!(format_mac("AABBCCDDEEFF"), "AA:BB:CC:DD:EE:FF");
    }

    #[test]
    fn test_infer_category_uses_aep_and_name() {
        assert_eq!(
            infer_category("HUAWEI FreeBuds 5", true, &["Audio.Headphone".into()], None),
            DeviceCategory::Earbuds
        );
        assert_eq!(
            infer_category("Keychron K2", false, &["Input.Keyboard".into()], None),
            DeviceCategory::Keyboard
        );
        assert_eq!(
            infer_category("Logitech Pebble", false, &["Input.Mouse".into()], None),
            DeviceCategory::Mouse
        );
        assert_eq!(
            infer_category("Bose QC45", true, &["Audio.Headphone".into()], None),
            DeviceCategory::Headphones
        );
    }

    #[test]
    fn test_battery_info_short_format() {
        let b = BatteryInfo {
            level: Some(85),
            source: BatterySource::Pnp,
            ..Default::default()
        };
        assert_eq!(b.primary_level(), Some(85));
        assert_eq!(b.format_short("盒"), "85%");
    }
}
