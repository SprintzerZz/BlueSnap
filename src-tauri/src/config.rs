//! Persistent user preferences (%APPDATA%\BlueSnap\config.json) and HKCU Run startup management.

use crate::models::normalize_mac;
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;
use winreg::enums::*;
use winreg::RegKey;

pub const APP_NAME: &str = "BlueSnap";
const RUN_REG_PATH: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";

pub fn default_config_path() -> PathBuf {
    if let Ok(appdata) = std::env::var("APPDATA") {
        return PathBuf::from(appdata).join(APP_NAME).join("config.json");
    }
    if let Ok(profile) = std::env::var("USERPROFILE") {
        return PathBuf::from(profile).join(".bluesnap").join("config.json");
    }
    PathBuf::from("bluesnap_config.json")
}

pub fn build_startup_command() -> String {
    match std::env::current_exe() {
        Ok(exe) => format!("\"{}\" --minimized", exe.display()),
        Err(_) => "BlueSnap.exe --minimized".to_string(),
    }
}

fn default_true() -> bool {
    true
}
fn default_threshold() -> u8 {
    20
}
fn default_poll() -> u64 {
    25
}
fn default_scan_duration() -> u64 {
    12
}
fn default_system() -> String {
    "system".to_string()
}
fn default_accent() -> String {
    "orange".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BlueSnapConfig {
    #[serde(default)]
    pub pinned_addresses: Vec<String>,
    #[serde(default)]
    pub tray_device_address: String,
    #[serde(default = "default_true")]
    pub hide_unnamed_scan: bool,
    #[serde(default = "default_threshold")]
    pub low_battery_threshold: u8,
    #[serde(default = "default_true")]
    pub low_battery_notify: bool,
    #[serde(default = "default_poll")]
    pub battery_poll_seconds: u64,
    #[serde(default = "default_scan_duration")]
    pub scan_duration_seconds: u64,
    #[serde(default)]
    pub launch_at_startup: bool,
    #[serde(default)]
    pub pin_flyout_window: bool,
    #[serde(default = "default_true")]
    pub auto_switch_audio_output: bool,
    #[serde(default = "default_system")]
    pub theme_mode: String, // "system" | "dark" | "light"
    #[serde(default = "default_accent")]
    pub accent_color: String, // "orange" | "blue" | "indigo" | "purple" | "pink" | "red" | "amber" | "green" | "teal" | "graphite"
    #[serde(default = "default_system")]
    pub language: String, // "system" | "zh" | "en"
}

impl Default for BlueSnapConfig {
    fn default() -> Self {
        Self {
            pinned_addresses: Vec::new(),
            tray_device_address: String::new(),
            hide_unnamed_scan: true,
            low_battery_threshold: 20,
            low_battery_notify: true,
            battery_poll_seconds: 25,
            scan_duration_seconds: 12,
            launch_at_startup: false,
            pin_flyout_window: false,
            auto_switch_audio_output: true,
            theme_mode: "system".to_string(),
            accent_color: "orange".to_string(),
            language: "system".to_string(),
        }
    }
}

impl BlueSnapConfig {
    pub fn is_pinned(&self, address: &str) -> bool {
        let norm = normalize_mac(address);
        self.pinned_addresses.iter().any(|a| a == &norm)
    }

    pub fn toggle_pin(&mut self, address: &str) -> bool {
        let norm = normalize_mac(address);
        if let Some(pos) = self.pinned_addresses.iter().position(|a| a == &norm) {
            self.pinned_addresses.remove(pos);
            false
        } else {
            self.pinned_addresses.insert(0, norm);
            true
        }
    }

    pub fn sanitize(&mut self) {
        self.pinned_addresses = self
            .pinned_addresses
            .iter()
            .map(|a| normalize_mac(a))
            .filter(|a| !a.is_empty())
            .collect();
        self.tray_device_address = normalize_mac(&self.tray_device_address);
        if !matches!(self.theme_mode.as_str(), "system" | "dark" | "light") {
            self.theme_mode = "system".to_string();
        }
        if !matches!(
            self.accent_color.as_str(),
            "orange" | "blue" | "indigo" | "purple" | "pink" | "red" | "amber" | "green" | "teal" | "graphite"
        ) {
            self.accent_color = "orange".to_string();
        }
        if !matches!(self.language.as_str(), "system" | "zh" | "en") {
            self.language = "system".to_string();
        }
        self.low_battery_threshold = self.low_battery_threshold.clamp(5, 50);
        self.battery_poll_seconds = self.battery_poll_seconds.clamp(10, 300);
        self.scan_duration_seconds = self.scan_duration_seconds.clamp(4, 30);
    }
}

#[derive(Debug)]
pub struct ConfigStore {
    pub path: PathBuf,
    pub config: BlueSnapConfig,
}

impl ConfigStore {
    pub fn load_default(sync_registry: bool) -> Self {
        Self::load_from(default_config_path(), sync_registry)
    }

    pub fn load_from(path: PathBuf, sync_registry: bool) -> Self {
        let mut config = fs::read_to_string(&path)
            .ok()
            .and_then(|txt| serde_json::from_str::<BlueSnapConfig>(&txt).ok())
            .unwrap_or_default();
        config.sanitize();
        if sync_registry {
            if let Some(reg_enabled) = Self::is_startup_registry_enabled() {
                config.launch_at_startup = reg_enabled;
            }
        }
        Self { path, config }
    }

    pub fn save(&self) -> Result<(), String> {
        if let Some(parent) = self.path.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let tmp = self.path.with_extension("tmp");
        let data = serde_json::to_string_pretty(&self.config).map_err(|e| e.to_string())?;
        fs::write(&tmp, data).map_err(|e| e.to_string())?;
        fs::rename(&tmp, &self.path).map_err(|e| e.to_string())
    }

    pub fn is_startup_registry_enabled() -> Option<bool> {
        let hkcu = RegKey::predef(HKEY_CURRENT_USER);
        let key = hkcu.open_subkey_with_flags(RUN_REG_PATH, KEY_READ).ok()?;
        match key.get_value::<String, _>(APP_NAME) {
            Ok(val) => Some(!val.trim().is_empty()),
            Err(_) => Some(false),
        }
    }

    pub fn apply_startup_registry(enabled: bool, command: Option<&str>) -> bool {
        let hkcu = RegKey::predef(HKEY_CURRENT_USER);
        let Ok(key) = hkcu.open_subkey_with_flags(RUN_REG_PATH, KEY_SET_VALUE) else {
            return false;
        };
        if enabled {
            let cmd = command
                .map(|s| s.to_string())
                .unwrap_or_else(build_startup_command);
            key.set_value(APP_NAME, &cmd).is_ok()
        } else {
            match key.delete_value(APP_NAME) {
                Ok(_) => true,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => true,
                Err(_) => false,
            }
        }
    }

    pub fn is_windows_light_theme() -> bool {
        let hkcu = RegKey::predef(HKEY_CURRENT_USER);
        let Ok(key) = hkcu.open_subkey_with_flags(
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            KEY_READ,
        ) else {
            return false;
        };
        key.get_value::<u32, _>("AppsUseLightTheme")
            .map(|v| v != 0)
            .unwrap_or(false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_config_store_roundtrip() {
        let dir = std::env::temp_dir().join(format!(
            "bluesnap_rs_cfg_{}",
            std::process::id()
        ));
        let _ = fs::create_dir_all(&dir);
        let cfg_file = dir.join("config.json");
        let _ = fs::remove_file(&cfg_file);

        let mut store = ConfigStore::load_from(cfg_file.clone(), false);
        assert!(store.config.toggle_pin("aabbccddeeff"));
        store.config.low_battery_threshold = 25;
        store.config.language = "en".to_string();
        store.save().expect("save config");

        let mut reloaded = ConfigStore::load_from(cfg_file.clone(), false);
        assert!(reloaded.config.is_pinned("AABBCCDDEEFF"));
        assert_eq!(reloaded.config.low_battery_threshold, 25);
        assert_eq!(reloaded.config.language, "en");
        assert!(!reloaded.config.toggle_pin("AABBCCDDEEFF"));

        let _ = fs::remove_dir_all(&dir);
    }
}
