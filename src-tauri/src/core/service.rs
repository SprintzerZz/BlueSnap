//! Reactive Tokio coordinator orchestrating Bluetooth engine, scanner, connector, battery monitor, and Tauri events.

use crate::config::{build_startup_command, BlueSnapConfig, ConfigStore};
use crate::core::battery::BatteryMonitor;
use crate::core::connector::BluetoothConnector;
use crate::core::hid_24g::probe_24g_devices;
use crate::core::vendors::VendorTelemetry;
use crate::core::win32_bt::apply_dwm_window_chrome;
use crate::core::winrt_bt::{
    fetch_paired_devices, get_bluetooth_radio_on, pair_discovered_device, set_bluetooth_radio_on,
    unpair_device, FastBluetoothScanner, PairedStateWatcher, PassiveVendorAdvListener,
};
use crate::i18n::{resolve_language, tr};
use crate::models::{
    normalize_mac, now_epoch_secs, AncMode, BatteryInfo, BluetoothDeviceInfo, ConnectionState,
    DiscoveredDevice,
};
use crate::tray::{update_tray, TRAY_ID};
use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::sync::Arc;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, Wry};
use tokio::sync::{mpsc, Mutex};

#[derive(Debug, Clone, Serialize)]
pub struct AppStateSnapshot {
    pub devices: Vec<BluetoothDeviceInfo>,
    pub scan_results: Vec<DiscoveredDevice>,
    pub is_scanning: bool,
    pub radio_on: Option<bool>,
    pub config: BlueSnapConfig,
    pub resolved_lang: String,
    pub resolved_dark: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct StatusBannerEvent {
    pub message: String,
    pub is_error: bool,
}

pub struct BlueSnapService {
    app: AppHandle<Wry>,
    config_store: Mutex<ConfigStore>,
    battery_monitor: Arc<BatteryMonitor>,
    connector: Arc<BluetoothConnector>,
    devices: Mutex<HashMap<String, BluetoothDeviceInfo>>,
    scan_results: Mutex<Vec<DiscoveredDevice>>,
    busy_macs: Mutex<HashMap<String, ConnectionState>>,
    radio_on: Mutex<Option<bool>>,
    watcher: PairedStateWatcher,
    passive_adv: PassiveVendorAdvListener,
    scanner: FastBluetoothScanner,
    scan_finish_tx: mpsc::UnboundedSender<()>,
}

impl BlueSnapService {
    pub fn create(app: AppHandle<Wry>) -> Arc<Self> {
        let config_store = ConfigStore::load_default(true);
        let battery_monitor = Arc::new(BatteryMonitor::new());
        let connector = Arc::new(BluetoothConnector::new());

        let (adv_tx, mut adv_rx) =
            mpsc::unbounded_channel::<(String, Option<u16>, Vec<u8>, HashMap<u16, Vec<u8>>)>();
        let adv_cb: crate::core::winrt_bt::AdvBatteryCallback = Arc::new(move |mac, cid, raw, svc| {
            let _ = adv_tx.send((mac, cid, raw, svc));
        });

        let (scan_finish_tx, mut scan_finish_rx) = mpsc::unbounded_channel::<()>();

        let svc = Arc::new(Self {
            app,
            config_store: Mutex::new(config_store),
            battery_monitor,
            connector,
            devices: Mutex::new(HashMap::new()),
            scan_results: Mutex::new(Vec::new()),
            busy_macs: Mutex::new(HashMap::new()),
            radio_on: Mutex::new(Some(true)),
            watcher: PairedStateWatcher::new(),
            passive_adv: PassiveVendorAdvListener::new(adv_cb.clone()),
            scanner: FastBluetoothScanner::new(adv_cb),
            scan_finish_tx,
        });

        // Background consumer for passive BLE vendor advertisements (Apple, Fast Pair, Xiaomi)
        let svc_adv = svc.clone();
        tauri::async_runtime::spawn(async move {
            while let Some((mac, cid, raw, svc_data)) = adv_rx.recv().await {
                if let Some(info) = svc_adv
                    .battery_monitor
                    .record_advertisement(&mac, cid, &raw, &svc_data)
                    .await
                {
                    let mut changed = false;
                    {
                        let mut devs = svc_adv.devices.lock().await;
                        if let Some(d) = devs.get_mut(&mac) {
                            d.battery = Some(info.clone());
                            if !info.protocol_label.is_empty() {
                                d.vendor_label = info.protocol_label;
                            }
                            d.last_seen = now_epoch_secs();
                            changed = true;
                        }
                    }
                    if changed {
                        svc_adv.emit_snapshot().await;
                    }
                }
            }
        });

        // Consumer for scan finished notifications
        let svc_fin = svc.clone();
        tauri::async_runtime::spawn(async move {
            while scan_finish_rx.recv().await.is_some() {
                svc_fin.passive_adv.start();
                svc_fin.emit_snapshot().await;
            }
        });

        svc
    }

    pub fn start(self: &Arc<Self>) {
        let (watch_tx, mut watch_rx) = mpsc::unbounded_channel::<()>();
        self.watcher.start(watch_tx);
        self.passive_adv.start();

        // Debounced PairedStateWatcher loop
        let svc_w = self.clone();
        tauri::async_runtime::spawn(async move {
            while watch_rx.recv().await.is_some() {
                tokio::time::sleep(Duration::from_millis(350)).await;
                while watch_rx.try_recv().is_ok() {}
                svc_w.refresh_devices(false).await;
            }
        });

        // Initial fast load
        let svc_init = self.clone();
        tauri::async_runtime::spawn(async move {
            svc_init.refresh_devices(true).await;
        });

        // Periodic background battery poll loop
        let svc_poll = self.clone();
        tauri::async_runtime::spawn(async move {
            loop {
                let secs = svc_poll
                    .config_store
                    .lock()
                    .await
                    .config
                    .battery_poll_seconds
                    .max(10);
                tokio::time::sleep(Duration::from_secs(secs)).await;
                svc_poll.refresh_batteries().await;
            }
        });
    }

    pub async fn shutdown(&self) {
        self.scanner.stop(None);
        self.passive_adv.stop();
        self.watcher.stop();
        self.battery_monitor.vendors.close_all().await;
        self.connector.close_all().await;
    }

    pub async fn snapshot(&self) -> AppStateSnapshot {
        let cfg = self.config_store.lock().await.config.clone();
        let resolved_lang = resolve_language(&cfg.language).to_string();
        let resolved_dark = match cfg.theme_mode.as_str() {
            "dark" => true,
            "light" => false,
            _ => !ConfigStore::is_windows_light_theme(),
        };
        let devices = self.sorted_devices(&cfg).await;
        let scan_results = self.scan_results.lock().await.clone();
        let radio_on = *self.radio_on.lock().await;

        AppStateSnapshot {
            devices,
            scan_results,
            is_scanning: self.scanner.is_running(),
            radio_on,
            config: cfg,
            resolved_lang,
            resolved_dark,
        }
    }

    async fn sorted_devices(&self, cfg: &BlueSnapConfig) -> Vec<BluetoothDeviceInfo> {
        let pin_rank: HashMap<&str, usize> = cfg
            .pinned_addresses
            .iter()
            .enumerate()
            .map(|(i, a)| (a.as_str(), i))
            .collect();
        let mut list: Vec<BluetoothDeviceInfo> =
            self.devices.lock().await.values().cloned().collect();
        list.sort_by(|a, b| {
            let key = |d: &BluetoothDeviceInfo| {
                let is_pin = if pin_rank.contains_key(d.address.as_str()) {
                    0u8
                } else {
                    1u8
                };
                let p_idx = pin_rank.get(d.address.as_str()).copied().unwrap_or(9999);
                let conn_rank = match d.state {
                    ConnectionState::Connected => 0u8,
                    ConnectionState::Connecting | ConnectionState::Disconnecting => 1u8,
                    ConnectionState::Disconnected => 2u8,
                };
                let audio_rank = if d.is_audio { 0u8 } else { 1u8 };
                (is_pin, p_idx, conn_rank, audio_rank, d.name.to_lowercase())
            };
            key(a).cmp(&key(b))
        });
        list
    }

    pub async fn emit_snapshot(&self) {
        let snap = self.snapshot().await;
        let _ = self.app.emit("state-snapshot", &snap);

        if let Some(tray) = self.app.tray_by_id(TRAY_ID) {
            update_tray(
                &self.app,
                &tray,
                &snap.devices,
                &snap.config.tray_device_address,
                snap.radio_on,
                snap.config.launch_at_startup,
                &snap.resolved_lang,
            );
        }
        if let Some(win) = self.app.get_webview_window("main") {
            let bg = if snap.resolved_dark {
                tauri::window::Color(0x10, 0x10, 0x12, 255)
            } else {
                tauri::window::Color(0xF3, 0xF3, 0xF3, 255)
            };
            let _ = win.set_background_color(Some(bg));
            if let Ok(hwnd) = win.hwnd() {
                apply_dwm_window_chrome(hwnd.0 as isize, snap.resolved_dark);
            }
        }
    }

    pub fn emit_status(&self, message: impl Into<String>, is_error: bool) {
        let _ = self.app.emit(
            "status-message",
            StatusBannerEvent {
                message: message.into(),
                is_error,
            },
        );
    }

    fn apply_telemetry(
        dev: &mut BluetoothDeviceInfo,
        bat: Option<&BatteryInfo>,
        tel: Option<&VendorTelemetry>,
    ) {
        if let Some(b) = bat {
            dev.battery = Some(b.clone());
            if !b.protocol_label.is_empty() && dev.vendor_label.is_empty() {
                dev.vendor_label = b.protocol_label.clone();
            }
        }
        if let Some(t) = tel {
            dev.vendor_protocol = t.vendor_key.clone();
            dev.vendor_label = t.vendor_label.clone();
            dev.supports_anc = t.supports_anc;
            if !t.supported_anc_modes.is_empty() {
                dev.supported_anc_modes = t.supported_anc_modes.clone();
            }
            if t.anc_mode != AncMode::Unknown {
                dev.anc_mode = t.anc_mode;
            }
        }
    }

    pub async fn refresh_devices(&self, allow_gatt: bool) {
        let (radio, paired, hid24g_res) = tokio::join!(
            get_bluetooth_radio_on(),
            fetch_paired_devices(),
            tokio::task::spawn_blocking(probe_24g_devices)
        );
        let hid24g = hid24g_res.unwrap_or_default();
        let (batteries, telemetries) = self
            .battery_monitor
            .refresh_all(&paired, allow_gatt, true)
            .await;

        *self.radio_on.lock().await = radio;
        let busy = self.busy_macs.lock().await.clone();

        let mut new_map = HashMap::new();
        for mut dev in paired {
            let addr = dev.address.clone();
            if let Some(&st) = busy.get(&addr) {
                dev.state = st;
            }
            Self::apply_telemetry(&mut dev, batteries.get(&addr), telemetries.get(&addr));
            new_map.insert(addr, dev);
        }
        for dev in hid24g {
            new_map.insert(dev.address.clone(), dev);
        }
        *self.devices.lock().await = new_map;
        self.emit_snapshot().await;
    }

    pub async fn refresh_batteries(&self) {
        let current_bt: Vec<BluetoothDeviceInfo> = self
            .devices
            .lock()
            .await
            .values()
            .filter(|d| !d.is_24g())
            .cloned()
            .collect();

        let (bt_res, hid24g_res) = tokio::join!(
            async {
                if current_bt.is_empty() {
                    (HashMap::new(), HashMap::new())
                } else {
                    self.battery_monitor
                        .refresh_all(&current_bt, true, true)
                        .await
                }
            },
            tokio::task::spawn_blocking(probe_24g_devices)
        );
        let (batteries, telemetries) = bt_res;
        let hid24g = hid24g_res.unwrap_or_default();

        let mut changed = false;
        {
            let mut map = self.devices.lock().await;
            for (mac, dev) in map.iter_mut() {
                if dev.is_24g() {
                    continue;
                }
                let bat = batteries.get(mac);
                let tel = telemetries.get(mac);
                if bat.is_some() || tel.is_some() {
                    Self::apply_telemetry(dev, bat, tel);
                    changed = true;
                }
            }

            let new_24g_ids: HashSet<String> = hid24g.iter().map(|d| d.address.clone()).collect();
            let prev_len = map.len();
            map.retain(|_, d| !d.is_24g() || new_24g_ids.contains(&d.address));
            if map.len() != prev_len {
                changed = true;
            }
            for dev in hid24g {
                let prev_bat = map
                    .get(&dev.address)
                    .and_then(|d| d.battery.as_ref())
                    .map(|b| (b.level, b.is_charging));
                let next_bat = dev.battery.as_ref().map(|b| (b.level, b.is_charging));
                if !map.contains_key(&dev.address) || prev_bat != next_bat {
                    changed = true;
                }
                map.insert(dev.address.clone(), dev);
            }
        }
        if changed {
            self.emit_snapshot().await;
        }
    }

    pub async fn toggle_radio(&self, enabled: bool) {
        let ok = set_bluetooth_radio_on(enabled).await;
        tokio::time::sleep(Duration::from_millis(500)).await;
        let state = get_bluetooth_radio_on().await;
        *self.radio_on.lock().await = state;
        let lang = {
            let cfg = self.config_store.lock().await;
            resolve_language(&cfg.config.language)
        };
        if ok {
            self.emit_status(tr(if enabled { "bt_on" } else { "bt_off" }, lang), false);
            self.refresh_devices(enabled).await;
        } else {
            self.emit_status(tr("bt_toggle_err", lang), true);
            self.emit_snapshot().await;
        }
    }

    pub async fn toggle_connection(self: &Arc<Self>, mac: String) {
        let norm = normalize_mac(&mac);
        let dev = {
            let devs = self.devices.lock().await;
            match devs.get(&norm) {
                Some(d) => d.clone(),
                None => return,
            }
        };
        if dev.is_24g() {
            return;
        }
        {
            let mut busy = self.busy_macs.lock().await;
            if busy.contains_key(&norm) {
                return;
            }
            let st = if dev.is_connected() {
                ConnectionState::Disconnecting
            } else {
                ConnectionState::Connecting
            };
            busy.insert(norm.clone(), st);
            if let Some(d) = self.devices.lock().await.get_mut(&norm) {
                d.state = st;
            }
        }
        self.emit_snapshot().await;

        let connecting = !dev.is_connected();
        let auto_switch = self
            .config_store
            .lock()
            .await
            .config
            .auto_switch_audio_output;

        let (ok, msg) = if connecting {
            self.connector.connect(&dev, auto_switch).await
        } else {
            self.battery_monitor.vendors.close_device(&norm).await;
            self.connector.disconnect(&dev).await
        };
        tokio::time::sleep(Duration::from_millis(900)).await;
        self.busy_macs.lock().await.remove(&norm);
        self.emit_status(format!("{}: {}", dev.name, msg), !ok);
        self.refresh_devices(true).await;

        if ok && connecting {
            let svc_later = self.clone();
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(Duration::from_millis(2200)).await;
                svc_later.refresh_devices(true).await;
            });
        }
    }

    pub async fn set_anc_mode(&self, mac: String, mode: AncMode) {
        let norm = normalize_mac(&mac);
        let (dev, prev_mode) = {
            let mut devs = self.devices.lock().await;
            let Some(d) = devs.get_mut(&norm) else {
                return;
            };
            if !d.is_connected() {
                return;
            }
            let prev = d.anc_mode;
            d.anc_mode = mode;
            (d.clone(), prev)
        };
        self.emit_snapshot().await;

        let (ok, msg) = self.battery_monitor.vendors.set_anc_mode(&dev, mode).await;
        if !ok {
            if let Some(d) = self.devices.lock().await.get_mut(&norm) {
                d.anc_mode = prev_mode;
            }
            self.emit_snapshot().await;
        }
        self.emit_status(format!("{}: {}", dev.name, msg), !ok);
    }

    pub async fn start_scan(self: &Arc<Self>) {
        let (paired_macs, paired_names) = {
            let devs = self.devices.lock().await;
            let macs: HashSet<String> = devs.keys().cloned().collect();
            let names: HashSet<String> = devs.values().map(|d| d.name.clone()).collect();
            (macs, names)
        };
        let dur = self
            .config_store
            .lock()
            .await
            .config
            .scan_duration_seconds;

        self.passive_adv.stop();
        self.scan_results.lock().await.clear();

        let (res_tx, mut res_rx) = mpsc::unbounded_channel::<Vec<DiscoveredDevice>>();
        self.scanner.start(
            dur,
            paired_macs,
            paired_names,
            res_tx,
            self.scan_finish_tx.clone(),
        );
        self.emit_snapshot().await;

        let svc_c = self.clone();
        tauri::async_runtime::spawn(async move {
            while let Some(list) = res_rx.recv().await {
                *svc_c.scan_results.lock().await = list;
                svc_c.emit_snapshot().await;
            }
        });
    }

    pub async fn stop_scan(&self) {
        self.scanner.stop(Some(&self.scan_finish_tx));
        self.emit_snapshot().await;
    }

    pub async fn pair_device(&self, candidate: DiscoveredDevice) {
        self.emit_status(format!("正在配对 {}...", candidate.name), false);
        let (ok, msg) = pair_discovered_device(candidate.clone()).await;
        self.emit_status(format!("{}: {}", candidate.name, msg), !ok);
        if ok {
            self.refresh_devices(true).await;
        }
    }

    pub async fn unpair_device(&self, mac: String) {
        let norm = normalize_mac(&mac);
        let dev = {
            let devs = self.devices.lock().await;
            match devs.get(&norm) {
                Some(d) => d.clone(),
                None => return,
            }
        };
        if dev.is_24g() {
            return;
        }
        self.battery_monitor.vendors.close_device(&norm).await;
        let (ok, msg) = unpair_device(dev.clone()).await;
        self.emit_status(format!("{}: {}", dev.name, msg), !ok);
        if ok {
            {
                let mut store = self.config_store.lock().await;
                store.config.pinned_addresses.retain(|a| a != &norm);
                if store.config.tray_device_address == norm {
                    store.config.tray_device_address.clear();
                }
                let _ = store.save();
            }
            self.refresh_devices(false).await;
        }
    }

    pub async fn toggle_pin(&self, mac: String) {
        {
            let mut store = self.config_store.lock().await;
            store.config.toggle_pin(&mac);
            let _ = store.save();
        }
        self.emit_snapshot().await;
    }

    pub async fn set_tray_target(&self, mac: String) {
        {
            let mut store = self.config_store.lock().await;
            store.config.tray_device_address = normalize_mac(&mac);
            let _ = store.save();
        }
        self.emit_snapshot().await;
    }

    pub async fn update_config(&self, patch: serde_json::Value) {
        {
            let mut store = self.config_store.lock().await;
            let cfg = &mut store.config;
            if let Some(v) = patch.get("hide_unnamed_scan").and_then(|v| v.as_bool()) {
                cfg.hide_unnamed_scan = v;
            }
            if let Some(v) = patch.get("low_battery_threshold").and_then(|v| v.as_u64()) {
                cfg.low_battery_threshold = v as u8;
            }
            if let Some(v) = patch.get("low_battery_notify").and_then(|v| v.as_bool()) {
                cfg.low_battery_notify = v;
            }
            if let Some(v) = patch.get("pin_flyout_window").and_then(|v| v.as_bool()) {
                cfg.pin_flyout_window = v;
            }
            if let Some(v) = patch.get("auto_switch_audio_output").and_then(|v| v.as_bool()) {
                cfg.auto_switch_audio_output = v;
            }
            if let Some(v) = patch.get("theme_mode").and_then(|v| v.as_str()) {
                cfg.theme_mode = v.to_string();
            }
            if let Some(v) = patch.get("accent_color").and_then(|v| v.as_str()) {
                cfg.accent_color = v.to_string();
            }
            if let Some(v) = patch.get("language").and_then(|v| v.as_str()) {
                cfg.language = v.to_string();
            }
            cfg.sanitize();
            let _ = store.save();
        }
        self.emit_snapshot().await;
    }

    pub async fn set_autostart(&self, enabled: bool) {
        let cmd = build_startup_command();
        let ok = ConfigStore::apply_startup_registry(enabled, Some(&cmd));
        let lang = {
            let mut store = self.config_store.lock().await;
            if ok {
                store.config.launch_at_startup = enabled;
                let _ = store.save();
            }
            resolve_language(&store.config.language)
        };
        if ok {
            self.emit_status(
                tr(
                    if enabled {
                        "msg_autostart_on"
                    } else {
                        "msg_autostart_off"
                    },
                    lang,
                ),
                false,
            );
        } else {
            self.emit_status(tr("msg_autostart_err", lang), true);
        }
        self.emit_snapshot().await;
    }

    pub async fn is_window_pinned(&self) -> bool {
        self.config_store.lock().await.config.pin_flyout_window
    }

    pub async fn force_refresh(&self) {
        self.battery_monitor.reset_backoff().await;
        self.refresh_devices(true).await;
    }
}
