//! Fast dual-stack WinRT Bluetooth enumeration, live watchers, RPA-deduplicated scan, and pairing.

use crate::core::vendors::parse_ble_vendor_advertisement;
use crate::core::win32_bt::{
    enum_win32_classic_devices, enumerate_bt_audio_endpoints, extract_mac_from_id,
    BluetoothAudioEndpoint,
};
use crate::models::{
    format_mac, infer_category, mac_to_u64, normalize_mac, normalize_mac_u64, now_epoch_secs,
    BluetoothDeviceInfo, ConnectionState, DeviceProtocol, DiscoveredDevice,
};
use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::sync::mpsc;
use windows::core::{Array, HSTRING, Interface};
use windows::Devices::Bluetooth::Advertisement::{
    BluetoothLEAdvertisementReceivedEventArgs, BluetoothLEAdvertisementWatcher,
    BluetoothLEScanningMode,
};
use windows::Devices::Bluetooth::{BluetoothDevice, BluetoothLEDevice};
use windows::Devices::Enumeration::{
    DeviceInformation, DeviceInformationKind, DeviceInformationUpdate, DevicePairingKinds,
    DevicePairingRequestedEventArgs, DevicePairingResultStatus, DeviceUnpairingResultStatus,
    DeviceWatcher, DeviceWatcherStatus,
};
use windows::Devices::Radios::{Radio, RadioKind, RadioState};
use windows::Foundation::{IPropertyValue, TypedEventHandler};
use windows::Foundation::Collections::{IIterable, IMapView};
use windows::Storage::Streams::DataReader;
use windows_core::IInspectable;

const CLASSIC_PROTOCOL_ID: &str = "{E0CBF06C-CD8B-4647-BB8A-263B43F0F974}";
const BLE_PROTOCOL_ID: &str = "{BB7BB05E-5972-42B5-94FC-76EAA7084D49}";

const AEP_PROPS: &[&str] = &[
    "System.Devices.Aep.DeviceAddress",
    "System.Devices.Aep.IsConnected",
    "System.Devices.Aep.IsPaired",
    "System.Devices.Aep.Category",
    "System.Devices.Aep.SignalStrength",
    "System.Devices.Aep.Bluetooth.Le.IsConnectable",
];

// ---------------------------------------------------------------------------
// WinRT Property Map helpers
// ---------------------------------------------------------------------------

fn prop_bool(props: &IMapView<HSTRING, IInspectable>, key: &str, default: bool) -> bool {
    let k = HSTRING::from(key);
    if props.HasKey(&k).unwrap_or(false) {
        if let Ok(val) = props.Lookup(&k) {
            if let Ok(pv) = val.cast::<IPropertyValue>() {
                if let Ok(b) = pv.GetBoolean() {
                    return b;
                }
            }
        }
    }
    default
}

fn prop_str(props: &IMapView<HSTRING, IInspectable>, key: &str) -> String {
    let k = HSTRING::from(key);
    if props.HasKey(&k).unwrap_or(false) {
        if let Ok(val) = props.Lookup(&k) {
            if let Ok(pv) = val.cast::<IPropertyValue>() {
                if let Ok(s) = pv.GetString() {
                    return s.to_string_lossy();
                }
            }
        }
    }
    String::new()
}

fn prop_i32(props: &IMapView<HSTRING, IInspectable>, key: &str) -> Option<i32> {
    let k = HSTRING::from(key);
    if props.HasKey(&k).unwrap_or(false) {
        if let Ok(val) = props.Lookup(&k) {
            if let Ok(pv) = val.cast::<IPropertyValue>() {
                if let Ok(v) = pv.GetInt32() {
                    return Some(v);
                }
                if let Ok(v) = pv.GetInt16() {
                    return Some(v as i32);
                }
            }
        }
    }
    None
}

fn prop_str_list(props: &IMapView<HSTRING, IInspectable>, key: &str) -> Vec<String> {
    let k = HSTRING::from(key);
    if props.HasKey(&k).unwrap_or(false) {
        if let Ok(val) = props.Lookup(&k) {
            if let Ok(pv) = val.cast::<IPropertyValue>() {
                let mut arr = Array::<HSTRING>::new();
                if pv.GetStringArray(&mut arr).is_ok() {
                    return arr.iter().map(|h| h.to_string_lossy()).collect();
                }
            }
        }
    }
    Vec::new()
}

fn mac_from_aep(di: &DeviceInformation) -> Option<String> {
    if let Ok(props) = di.Properties() {
        let addr = prop_str(&props, "System.Devices.Aep.DeviceAddress");
        let norm = normalize_mac(&addr);
        if norm.len() == 12 {
            return Some(norm);
        }
    }
    if let Ok(id) = di.Id() {
        return extract_mac_from_id(&id.to_string_lossy());
    }
    None
}

/// Minimal WinRT `IIterable<HSTRING>` implementation for passing AEP property keys to WinRT APIs.
#[windows::core::implement(IIterable<HSTRING>)]
struct HStringVec(Vec<HSTRING>);

#[windows::core::implement(windows::Foundation::Collections::IIterator<HSTRING>)]
struct HStringIter {
    items: Vec<HSTRING>,
    idx: std::sync::atomic::AtomicUsize,
}

impl windows::Foundation::Collections::IIterable_Impl<HSTRING> for HStringVec_Impl {
    fn First(&self) -> windows::core::Result<windows::Foundation::Collections::IIterator<HSTRING>> {
        Ok(HStringIter {
            items: self.0.clone(),
            idx: std::sync::atomic::AtomicUsize::new(0),
        }
        .into())
    }
}

impl windows::Foundation::Collections::IIterator_Impl<HSTRING> for HStringIter_Impl {
    fn Current(&self) -> windows::core::Result<HSTRING> {
        let i = self.idx.load(Ordering::Acquire);
        self.items
            .get(i)
            .cloned()
            .ok_or_else(|| windows::core::Error::from(windows::Win32::Foundation::E_BOUNDS))
    }

    fn HasCurrent(&self) -> windows::core::Result<bool> {
        Ok(self.idx.load(Ordering::Acquire) < self.items.len())
    }

    fn MoveNext(&self) -> windows::core::Result<bool> {
        let next = self.idx.fetch_add(1, Ordering::AcqRel) + 1;
        Ok(next < self.items.len())
    }

    fn GetMany(&self, items: &mut [HSTRING]) -> windows::core::Result<u32> {
        let mut count = 0u32;
        for slot in items.iter_mut() {
            let i = self.idx.load(Ordering::Acquire);
            if i >= self.items.len() {
                break;
            }
            *slot = self.items[i].clone();
            self.idx.fetch_add(1, Ordering::AcqRel);
            count += 1;
        }
        Ok(count)
    }
}

fn aep_props_iterable(keys: &[&str]) -> IIterable<HSTRING> {
    HStringVec(keys.iter().map(|s| HSTRING::from(*s)).collect()).into()
}

// ---------------------------------------------------------------------------
// Radio State Control
// ---------------------------------------------------------------------------

pub async fn get_bluetooth_radio_on() -> Option<bool> {
    tokio::task::spawn_blocking(|| {
        let radios = Radio::GetRadiosAsync().ok()?.get().ok()?;
        for i in 0..radios.Size().unwrap_or(0) {
            if let Ok(r) = radios.GetAt(i) {
                if r.Kind().ok() == Some(RadioKind::Bluetooth) {
                    return r.State().ok().map(|s| s == RadioState::On);
                }
            }
        }
        None
    })
    .await
    .ok()
    .flatten()
}

pub async fn set_bluetooth_radio_on(enabled: bool) -> bool {
    tokio::task::spawn_blocking(move || {
        let Ok(op) = Radio::GetRadiosAsync() else {
            return false;
        };
        let Ok(radios) = op.get() else {
            return false;
        };
        for i in 0..radios.Size().unwrap_or(0) {
            if let Ok(r) = radios.GetAt(i) {
                if r.Kind().ok() == Some(RadioKind::Bluetooth) {
                    let target = if enabled {
                        RadioState::On
                    } else {
                        RadioState::Off
                    };
                    return r
                        .SetStateAsync(target)
                        .and_then(|o| o.get())
                        .is_ok();
                }
            }
        }
        false
    })
    .await
    .unwrap_or(false)
}

// ---------------------------------------------------------------------------
// <100ms Parallel Paired Device Enumeration (Classic + BLE + Audio Endpoints)
// ---------------------------------------------------------------------------

struct RawWinrtDev {
    mac: String,
    id: String,
    name: String,
    connected: bool,
    cats: Vec<String>,
}

fn query_winrt_paired_sync(is_ble: bool) -> Vec<RawWinrtDev> {
    let mut out = Vec::new();
    let selector = if is_ble {
        BluetoothLEDevice::GetDeviceSelectorFromPairingState(true)
    } else {
        BluetoothDevice::GetDeviceSelectorFromPairingState(true)
    };
    let Ok(aqs) = selector else {
        return out;
    };
    let props = aep_props_iterable(AEP_PROPS);
    let Ok(op) = DeviceInformation::FindAllAsyncAqsFilterAndAdditionalProperties(&aqs, &props) else {
        return out;
    };
    let Ok(coll) = op.get() else {
        return out;
    };
    for i in 0..coll.Size().unwrap_or(0) {
        let Ok(di) = coll.GetAt(i) else {
            continue;
        };
        let Some(mac) = mac_from_aep(&di) else {
            continue;
        };
        let id = di.Id().map(|s| s.to_string_lossy()).unwrap_or_default();
        let name = di
            .Name()
            .map(|s| s.to_string_lossy().trim().to_string())
            .unwrap_or_default();
        let (connected, cats) = match di.Properties() {
            Ok(p) => (
                prop_bool(&p, "System.Devices.Aep.IsConnected", false),
                prop_str_list(&p, "System.Devices.Aep.Category"),
            ),
            Err(_) => (false, Vec::new()),
        };
        out.push(RawWinrtDev {
            mac,
            id,
            name,
            connected,
            cats,
        });
    }
    out
}

pub async fn fetch_paired_devices() -> Vec<BluetoothDeviceInfo> {
    let f_classic_w32 = tokio::task::spawn_blocking(|| enum_win32_classic_devices(false));
    let f_audio = tokio::task::spawn_blocking(enumerate_bt_audio_endpoints);
    let f_classic_rt = tokio::task::spawn_blocking(|| query_winrt_paired_sync(false));
    let f_ble_rt = tokio::task::spawn_blocking(|| query_winrt_paired_sync(true));

    let (w32_classic, audio_eps, rt_classic, rt_ble) =
        tokio::join!(f_classic_w32, f_audio, f_classic_rt, f_ble_rt);

    let w32_classic = w32_classic.unwrap_or_default();
    let audio_eps = audio_eps.unwrap_or_default();
    let rt_classic = rt_classic.unwrap_or_default();
    let rt_ble = rt_ble.unwrap_or_default();

    let mut audio_by_mac: HashMap<String, BluetoothAudioEndpoint> = HashMap::new();
    for ep in audio_eps {
        let prefer = !audio_by_mac.contains_key(&ep.mac)
            || ep.adapter_device_id.to_ascii_lowercase().contains("0000110b");
        if prefer {
            audio_by_mac.insert(ep.mac.clone(), ep);
        }
    }

    let mut devices: HashMap<String, BluetoothDeviceInfo> = HashMap::new();

    // 1. Seed from Win32 Classic cache
    for rec in w32_classic {
        if !(rec.remembered || rec.authenticated || rec.connected) {
            continue;
        }
        let ep = audio_by_mac.get(&rec.mac);
        let is_audio = ep.is_some() || (((rec.cod >> 8) & 0x1F) == 0x04);
        let is_conn = rec.connected || ep.map(|e| e.is_active).unwrap_or(false);
        let mut dev = BluetoothDeviceInfo::new(rec.mac.clone(), rec.name.clone());
        dev.protocol = DeviceProtocol::Classic;
        dev.category = infer_category(&rec.name, is_audio, &[], Some(rec.cod));
        dev.state = if is_conn {
            ConnectionState::Connected
        } else {
            ConnectionState::Disconnected
        };
        dev.is_audio = is_audio;
        if let Some(e) = ep {
            dev.audio_endpoint_id = e.endpoint_id.clone();
        }
        devices.insert(rec.mac, dev);
    }

    // 2. Enrich with WinRT Classic AEP IDs
    for di in rt_classic {
        let ep = audio_by_mac.get(&di.mac);
        let is_conn = di.connected || ep.map(|e| e.is_active).unwrap_or(false);
        if let Some(existing) = devices.get_mut(&di.mac) {
            existing.device_id = di.id;
            if !di.name.is_empty() && (existing.name.is_empty() || existing.name == di.mac) {
                existing.name = di.name;
            }
            existing.category = infer_category(&existing.name, existing.is_audio, &di.cats, None);
            if is_conn {
                existing.state = ConnectionState::Connected;
            }
        } else {
            let name = if di.name.is_empty() {
                di.mac.clone()
            } else {
                di.name
            };
            let is_audio = ep.is_some()
                || di
                    .cats
                    .iter()
                    .any(|c| c.to_ascii_lowercase().contains("audio"));
            let mut dev = BluetoothDeviceInfo::new(di.mac.clone(), name.clone());
            dev.protocol = DeviceProtocol::Classic;
            dev.category = infer_category(&name, is_audio, &di.cats, None);
            dev.state = if is_conn {
                ConnectionState::Connected
            } else {
                ConnectionState::Disconnected
            };
            dev.is_audio = is_audio;
            dev.device_id = di.id;
            if let Some(e) = ep {
                dev.audio_endpoint_id = e.endpoint_id.clone();
            }
            devices.insert(di.mac, dev);
        }
    }

    // 3. Merge paired BLE devices
    for di in rt_ble {
        if let Some(existing) = devices.get_mut(&di.mac) {
            existing.protocol = DeviceProtocol::Dual;
            existing.ble_device_id = di.id;
            if di.connected {
                existing.state = ConnectionState::Connected;
            }
        } else {
            let name = if di.name.is_empty() {
                di.mac.clone()
            } else {
                di.name
            };
            let mut dev = BluetoothDeviceInfo::new(di.mac.clone(), name.clone());
            dev.protocol = DeviceProtocol::Ble;
            dev.category = infer_category(&name, false, &di.cats, None);
            dev.state = if di.connected {
                ConnectionState::Connected
            } else {
                ConnectionState::Disconnected
            };
            dev.is_audio = false;
            dev.device_id = di.id.clone();
            dev.ble_device_id = di.id;
            devices.insert(di.mac, dev);
        }
    }

    devices.into_values().collect()
}

// ---------------------------------------------------------------------------
// BLE Advertisement Payload Extraction & Passive Vendor Listener
// ---------------------------------------------------------------------------

pub type AdvBatteryCallback = Arc<dyn Fn(String, Option<u16>, Vec<u8>, HashMap<u16, Vec<u8>>) + Send + Sync>;

fn extract_ble_adv_payloads(
    args: &BluetoothLEAdvertisementReceivedEventArgs,
) -> (Vec<(u16, Vec<u8>)>, HashMap<u16, Vec<u8>>) {
    let mut mfr_list = Vec::new();
    let mut svc_data = HashMap::new();
    let Ok(adv) = args.Advertisement() else {
        return (mfr_list, svc_data);
    };

    if let Ok(mfrs) = adv.ManufacturerData() {
        for i in 0..mfrs.Size().unwrap_or(0) {
            if let Ok(sec) = mfrs.GetAt(i) {
                if let (Ok(cid), Ok(buf)) = (sec.CompanyId(), sec.Data()) {
                    let len = buf.Length().unwrap_or(0) as usize;
                    if len > 0 {
                        if let Ok(reader) = DataReader::FromBuffer(&buf) {
                            let mut raw = vec![0u8; len];
                            if reader.ReadBytes(&mut raw).is_ok() {
                                mfr_list.push((cid, raw));
                            }
                        }
                    }
                }
            }
        }
    }

    if let Ok(secs) = adv.DataSections() {
        for i in 0..secs.Size().unwrap_or(0) {
            if let Ok(sec) = secs.GetAt(i) {
                if sec.DataType().ok() == Some(0x16) {
                    if let Ok(buf) = sec.Data() {
                        let len = buf.Length().unwrap_or(0) as usize;
                        if len >= 3 {
                            if let Ok(reader) = DataReader::FromBuffer(&buf) {
                                let mut raw = vec![0u8; len];
                                if reader.ReadBytes(&mut raw).is_ok() {
                                    let uuid16 = u16::from_le_bytes([raw[0], raw[1]]);
                                    svc_data.insert(uuid16, raw[2..].to_vec());
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    (mfr_list, svc_data)
}

pub struct PassiveVendorAdvListener {
    watcher: Mutex<Option<BluetoothLEAdvertisementWatcher>>,
    on_battery_adv: AdvBatteryCallback,
}

unsafe impl Send for PassiveVendorAdvListener {}
unsafe impl Sync for PassiveVendorAdvListener {}

impl PassiveVendorAdvListener {
    pub fn new(on_battery_adv: AdvBatteryCallback) -> Self {
        Self {
            watcher: Mutex::new(None),
            on_battery_adv,
        }
    }

    pub fn start(&self) {
        let mut guard = self.watcher.lock().unwrap();
        if guard.is_some() {
            return;
        }
        let Ok(w) = BluetoothLEAdvertisementWatcher::new() else {
            return;
        };
        let _ = w.SetScanningMode(BluetoothLEScanningMode::Passive);
        let cb = self.on_battery_adv.clone();
        let handler = TypedEventHandler::new(
            move |_sender: &Option<BluetoothLEAdvertisementWatcher>,
                  args: &Option<BluetoothLEAdvertisementReceivedEventArgs>| {
                if let Some(a) = args {
                    if let Ok(addr) = a.BluetoothAddress() {
                        let mac = normalize_mac_u64(addr);
                        let (mfr_list, svc_data) = extract_ble_adv_payloads(a);
                        for (cid, raw) in mfr_list {
                            if cid == 0x004C || cid == 0x038F {
                                cb(mac.clone(), Some(cid), raw, svc_data.clone());
                            }
                        }
                        if svc_data.contains_key(&0xFE2C) {
                            cb(mac, None, Vec::new(), svc_data);
                        }
                    }
                }
                Ok(())
            },
        );
        if w.Received(&handler).is_ok() && w.Start().is_ok() {
            *guard = Some(w);
        }
    }

    pub fn stop(&self) {
        if let Some(w) = self.watcher.lock().unwrap().take() {
            let _ = w.Stop();
        }
    }
}

// ---------------------------------------------------------------------------
// Live Paired State Watcher
// ---------------------------------------------------------------------------

pub struct PairedStateWatcher {
    watchers: Mutex<Vec<DeviceWatcher>>,
}

unsafe impl Send for PairedStateWatcher {}
unsafe impl Sync for PairedStateWatcher {}

impl PairedStateWatcher {
    pub fn new() -> Self {
        Self {
            watchers: Mutex::new(Vec::new()),
        }
    }

    pub fn start(&self, notify_tx: mpsc::UnboundedSender<()>) {
        let mut guard = self.watchers.lock().unwrap();
        if !guard.is_empty() {
            return;
        }
        let selectors = [
            BluetoothDevice::GetDeviceSelectorFromPairingState(true).ok(),
            BluetoothLEDevice::GetDeviceSelectorFromPairingState(true).ok(),
        ];
        for aqs in selectors.into_iter().flatten() {
            let props = aep_props_iterable(&[
                "System.Devices.Aep.IsConnected",
                "System.Devices.Aep.IsPaired",
            ]);
            let Ok(w) = DeviceInformation::CreateWatcherAqsFilterAndAdditionalProperties(&aqs, &props)
            else {
                continue;
            };
            let tx1 = notify_tx.clone();
            let _ = w.Added(&TypedEventHandler::new(move |_, _| {
                let _ = tx1.send(());
                Ok(())
            }));
            let tx2 = notify_tx.clone();
            let _ = w.Updated(&TypedEventHandler::new(move |_, _| {
                let _ = tx2.send(());
                Ok(())
            }));
            let tx3 = notify_tx.clone();
            let _ = w.Removed(&TypedEventHandler::new(move |_, _| {
                let _ = tx3.send(());
                Ok(())
            }));
            if w.Start().is_ok() {
                guard.push(w);
            }
        }
    }

    pub fn stop(&self) {
        let list: Vec<DeviceWatcher> = self.watchers.lock().unwrap().drain(..).collect();
        for w in list {
            if let Ok(st) = w.Status() {
                if st == DeviceWatcherStatus::Started
                    || st == DeviceWatcherStatus::EnumerationCompleted
                {
                    let _ = w.Stop();
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Smart BLE RPA & Dual-Mode Companion Deduplication
// ---------------------------------------------------------------------------

static LE_COMPANION_PREFIX_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?i)^(?:le-p-|le[-_\s]|ble[-_\s])(.+)$").unwrap());

pub fn is_ble_rpa(mac: &str) -> bool {
    let clean = normalize_mac(mac);
    if clean.len() != 12 {
        return false;
    }
    u8::from_str_radix(&clean[0..2], 16)
        .map(|msb| (msb & 0xC0) == 0x40)
        .unwrap_or(false)
}

pub fn strip_le_companion_prefix(name: &str) -> Option<String> {
    let caps = LE_COMPANION_PREFIX_RE.captures(name.trim())?;
    let base = caps.get(1)?.as_str().trim();
    if base.is_empty() {
        None
    } else {
        Some(base.to_string())
    }
}

pub fn deduplicate_scan_results(
    devices: &[DiscoveredDevice],
    paired_names: &HashSet<String>,
) -> Vec<DiscoveredDevice> {
    let mut paired_norm: HashSet<String> = paired_names
        .iter()
        .map(|n| n.trim().to_lowercase())
        .filter(|n| !n.is_empty())
        .collect();
    let extra: Vec<String> = paired_norm
        .iter()
        .filter_map(|n| strip_le_companion_prefix(n).map(|s| s.to_lowercase()))
        .collect();
    paired_norm.extend(extra);

    // 1. Drop BLE-only companion shadows whose base name is already paired
    let mut filtered: Vec<DiscoveredDevice> = Vec::with_capacity(devices.len());
    for d in devices {
        if d.protocol == DeviceProtocol::Ble && !d.is_unnamed {
            if let Some(base) = strip_le_companion_prefix(&d.name) {
                if paired_norm.contains(&base.to_lowercase()) {
                    continue;
                }
            }
        }
        filtered.push(d.clone());
    }

    // 2. Merge LE-<Name> BLE shadow into discovered Classic/Dual device in the same scan
    let mut classic_indices: HashMap<String, usize> = HashMap::new();
    for (idx, d) in filtered.iter().enumerate() {
        if !d.is_unnamed
            && matches!(d.protocol, DeviceProtocol::Classic | DeviceProtocol::Dual)
        {
            let key = d.name.trim().to_lowercase();
            let replace = match classic_indices.get(&key) {
                None => true,
                Some(&prev_i) => {
                    d.rssi.unwrap_or(-120) > filtered[prev_i].rssi.unwrap_or(-120)
                }
            };
            if replace {
                classic_indices.insert(key, idx);
            }
        }
    }

    let mut merged_drop = vec![false; filtered.len()];
    for i in 0..filtered.len() {
        if filtered[i].protocol == DeviceProtocol::Ble && !filtered[i].is_unnamed {
            if let Some(base) = strip_le_companion_prefix(&filtered[i].name) {
                if let Some(&target_idx) = classic_indices.get(&base.to_lowercase()) {
                    let shadow_rssi = filtered[i].rssi;
                    let shadow_bat = filtered[i].battery_hint.clone();
                    filtered[target_idx].protocol = DeviceProtocol::Dual;
                    if filtered[target_idx].rssi.is_none() {
                        filtered[target_idx].rssi = shadow_rssi;
                    }
                    if filtered[target_idx].battery_hint.is_none() {
                        filtered[target_idx].battery_hint = shadow_bat;
                    }
                    merged_drop[i] = true;
                }
            }
        }
    }

    // 3. Collapse duplicate named entries (rotating BLE RPAs, L+R buds, Classic+BLE same name)
    let mut unnamed = Vec::new();
    let mut named_groups: HashMap<String, Vec<DiscoveredDevice>> = HashMap::new();
    for (i, d) in filtered.into_iter().enumerate() {
        if merged_drop[i] {
            continue;
        }
        if d.is_unnamed {
            unnamed.push(d);
        } else {
            named_groups
                .entry(d.name.trim().to_lowercase())
                .or_default()
                .push(d);
        }
    }

    let mut result = Vec::new();
    for group in named_groups.into_values() {
        if group.len() == 1 {
            result.push(group.into_iter().next().unwrap());
            continue;
        }
        let has_ble_or_rpa = group
            .iter()
            .any(|c| c.protocol == DeviceProtocol::Ble || is_ble_rpa(&c.address));
        if !has_ble_or_rpa {
            result.extend(group);
            continue;
        }

        let newest_ts = group
            .iter()
            .map(|c| c.last_seen)
            .fold(f64::NEG_INFINITY, f64::max);

        let best_idx = group
            .iter()
            .enumerate()
            .max_by(|(_, a), (_, b)| {
                let score = |c: &DiscoveredDevice| {
                    let proto_rank = match c.protocol {
                        DeviceProtocol::Classic | DeviceProtocol::Dual => 2,
                        DeviceProtocol::Ble => 1,
                        DeviceProtocol::Hid24g => 0,
                    };
                    let fresh_rank = if proto_rank == 2 || (newest_ts - c.last_seen) <= 4.0 {
                        1
                    } else {
                        0
                    };
                    let aep_rank = if !c.device_id.is_empty() { 1 } else { 0 };
                    let rssi_rank = c.rssi.unwrap_or(-120);
                    let ts_ms = (c.last_seen * 1000.0) as i64;
                    (proto_rank, fresh_rank, aep_rank, rssi_rank, ts_ms)
                };
                score(a).cmp(&score(b))
            })
            .map(|(i, _)| i)
            .unwrap_or(0);

        let any_ble = group
            .iter()
            .any(|c| matches!(c.protocol, DeviceProtocol::Ble | DeviceProtocol::Dual));
        let max_rssi = group.iter().filter_map(|c| c.rssi).max();
        let any_bat = group.iter().find_map(|c| c.battery_hint.clone());

        let mut winner = group.into_iter().nth(best_idx).unwrap();
        if winner.protocol == DeviceProtocol::Classic && any_ble {
            winner.protocol = DeviceProtocol::Dual;
        }
        if winner.rssi.is_none() {
            winner.rssi = max_rssi;
        }
        if winner.battery_hint.is_none() {
            winner.battery_hint = any_bat;
        }
        result.push(winner);
    }

    result.extend(unnamed);
    result.sort_by(|a, b| {
        let key = |d: &DiscoveredDevice| {
            let unnamed_rank = if d.is_unnamed { 1u8 } else { 0u8 };
            let le_shadow_rank = if d.protocol == DeviceProtocol::Ble
                && strip_le_companion_prefix(&d.name).is_some()
            {
                1u8
            } else {
                0u8
            };
            let neg_rssi = -d.rssi.unwrap_or(-120);
            (unnamed_rank, le_shadow_rank, neg_rssi, d.name.to_lowercase())
        };
        key(a).cmp(&key(b))
    });
    result
}

// ---------------------------------------------------------------------------
// Parallel Streaming FastBluetoothScanner
// ---------------------------------------------------------------------------

struct ScanState {
    devices: HashMap<String, DiscoveredDevice>,
    paired_macs: HashSet<String>,
    paired_names: HashSet<String>,
    ble_watcher: Option<BluetoothLEAdvertisementWatcher>,
    aep_watchers: Vec<DeviceWatcher>,
}

pub struct FastBluetoothScanner {
    running: Arc<AtomicBool>,
    state: Arc<Mutex<ScanState>>,
    on_battery_adv: AdvBatteryCallback,
}

unsafe impl Send for FastBluetoothScanner {}
unsafe impl Sync for FastBluetoothScanner {}

impl FastBluetoothScanner {
    pub fn new(on_battery_adv: AdvBatteryCallback) -> Self {
        Self {
            running: Arc::new(AtomicBool::new(false)),
            state: Arc::new(Mutex::new(ScanState {
                devices: HashMap::new(),
                paired_macs: HashSet::new(),
                paired_names: HashSet::new(),
                ble_watcher: None,
                aep_watchers: Vec::new(),
            })),
            on_battery_adv,
        }
    }

    pub fn is_running(&self) -> bool {
        self.running.load(Ordering::Acquire)
    }

    pub fn start(
        &self,
        duration_secs: u64,
        paired_macs: HashSet<String>,
        paired_names: HashSet<String>,
        results_tx: mpsc::UnboundedSender<Vec<DiscoveredDevice>>,
        finished_tx: mpsc::UnboundedSender<()>,
    ) {
        self.stop(None);

        {
            let mut st = self.state.lock().unwrap();
            st.devices.clear();
            st.paired_macs = paired_macs.into_iter().map(|m| normalize_mac(&m)).collect();
            st.paired_names = paired_names;
        }
        self.running.store(true, Ordering::Release);

        // 1. Active BLE Advertisement Watcher (milliseconds latency)
        if let Ok(adv) = BluetoothLEAdvertisementWatcher::new() {
            let _ = adv.SetScanningMode(BluetoothLEScanningMode::Active);
            let running = self.running.clone();
            let state = self.state.clone();
            let bat_cb = self.on_battery_adv.clone();

            let handler = TypedEventHandler::new(
                move |_s: &Option<BluetoothLEAdvertisementWatcher>,
                      args: &Option<BluetoothLEAdvertisementReceivedEventArgs>| {
                    if !running.load(Ordering::Acquire) {
                        return Ok(());
                    }
                    let Some(a) = args else { return Ok(()) };
                    let Ok(addr) = a.BluetoothAddress() else {
                        return Ok(());
                    };
                    let mac = normalize_mac_u64(addr);
                    let rssi = a.RawSignalStrengthInDBm().ok().map(|v| v as i32);
                    let is_connectable = a.IsConnectable().unwrap_or(false);
                    let mut local_name = a
                        .Advertisement()
                        .ok()
                        .and_then(|ad| ad.LocalName().ok())
                        .map(|s| s.to_string_lossy().trim().to_string())
                        .unwrap_or_default();

                    let (mfr_list, svc_data) = extract_ble_adv_payloads(a);
                    let mut mfr_id = None;
                    let mut battery_hint = None;
                    for (cid, raw) in &mfr_list {
                        mfr_id = Some(*cid);
                        bat_cb(mac.clone(), Some(*cid), raw.clone(), svc_data.clone());
                        if battery_hint.is_none() {
                            battery_hint = parse_ble_vendor_advertisement(Some(*cid), raw, &svc_data);
                        }
                    }
                    if battery_hint.is_none() && !svc_data.is_empty() {
                        bat_cb(mac.clone(), None, Vec::new(), svc_data.clone());
                        battery_hint = parse_ble_vendor_advertisement(None, &[], &svc_data);
                    }

                    // Drop non-connectable beacons (iBeacons, Find My, AirDrop, Nearby Share)
                    if !is_connectable {
                        return Ok(());
                    }

                    if local_name.is_empty() {
                        if let Some(ref bh) = battery_hint {
                            if !bh.model_hint.is_empty() {
                                local_name = bh.model_hint.clone();
                            }
                        }
                    }

                    if let Ok(mut st) = state.lock() {
                        if st.paired_macs.contains(&mac) {
                            return Ok(());
                        }
                        if let Some(existing) = st.devices.get_mut(&mac) {
                            existing.rssi = rssi;
                            existing.last_seen = now_epoch_secs();
                            if !local_name.is_empty() && existing.is_unnamed {
                                existing.name = local_name.clone();
                                existing.is_unnamed =
                                    DiscoveredDevice::compute_is_unnamed(&existing.name, &mac);
                                existing.category = infer_category(&local_name, false, &[], None);
                            }
                            if battery_hint.is_some() {
                                existing.battery_hint = battery_hint;
                            }
                            if mfr_id.is_some() {
                                existing.manufacturer_id = mfr_id;
                            }
                        } else {
                            let formatted = format_mac(&mac);
                            let display_name = if local_name.is_empty() {
                                formatted.clone()
                            } else {
                                local_name.clone()
                            };
                            let is_unnamed =
                                DiscoveredDevice::compute_is_unnamed(&display_name, &mac);
                            st.devices.insert(
                                mac.clone(),
                                DiscoveredDevice {
                                    address: mac,
                                    formatted_mac: formatted,
                                    name: display_name,
                                    protocol: DeviceProtocol::Ble,
                                    rssi,
                                    is_connectable,
                                    is_paired: false,
                                    is_unnamed,
                                    device_id: String::new(),
                                    category: infer_category(&local_name, false, &[], None),
                                    battery_hint,
                                    manufacturer_id: mfr_id,
                                    last_seen: now_epoch_secs(),
                                },
                            );
                        }
                    }
                    Ok(())
                },
            );

            if adv.Received(&handler).is_ok() && adv.Start().is_ok() {
                self.state.lock().unwrap().ble_watcher = Some(adv);
            }
        }

        // 2. Parallel Classic + BLE AEP Discovery Watchers
        for (proto_id, proto_enum) in [
            (CLASSIC_PROTOCOL_ID, DeviceProtocol::Classic),
            (BLE_PROTOCOL_ID, DeviceProtocol::Ble),
        ] {
            let aqs = HSTRING::from(format!(
                "System.Devices.Aep.ProtocolId:=\"{}\" AND System.Devices.Aep.IsPaired:=System.StructuredQueryType.Boolean#False",
                proto_id
            ));
            let props = aep_props_iterable(AEP_PROPS);
            let Ok(watcher) = DeviceInformation::CreateWatcherWithKindAqsFilterAndAdditionalProperties(
                &aqs,
                &props,
                DeviceInformationKind::AssociationEndpoint,
            ) else {
                continue;
            };

            let r_add = self.running.clone();
            let st_add = self.state.clone();
            let _ = watcher.Added(&TypedEventHandler::new(
                move |_s: &Option<DeviceWatcher>, info: &Option<DeviceInformation>| {
                    if !r_add.load(Ordering::Acquire) {
                        return Ok(());
                    }
                    let Some(di) = info else { return Ok(()) };
                    let Some(mac) = mac_from_aep(di) else {
                        return Ok(());
                    };
                    let dev_id = di.Id().map(|s| s.to_string_lossy()).unwrap_or_default();
                    let name = di
                        .Name()
                        .map(|s| s.to_string_lossy().trim().to_string())
                        .unwrap_or_default();
                    let (is_paired, rssi, cats) = match di.Properties() {
                        Ok(p) => (
                            prop_bool(&p, "System.Devices.Aep.IsPaired", false),
                            prop_i32(&p, "System.Devices.Aep.SignalStrength"),
                            prop_str_list(&p, "System.Devices.Aep.Category"),
                        ),
                        Err(_) => (false, None, Vec::new()),
                    };
                    if is_paired {
                        return Ok(());
                    }
                    if let Ok(mut st) = st_add.lock() {
                        if st.paired_macs.contains(&mac) {
                            return Ok(());
                        }
                        if let Some(existing) = st.devices.get_mut(&mac) {
                            if existing.device_id.is_empty() {
                                existing.device_id = dev_id;
                            }
                            if !name.is_empty()
                                && (existing.is_unnamed || proto_enum == DeviceProtocol::Classic)
                            {
                                existing.name = name.clone();
                                existing.is_unnamed =
                                    DiscoveredDevice::compute_is_unnamed(&existing.name, &mac);
                                existing.category = infer_category(&name, false, &cats, None);
                            }
                            if existing.protocol != proto_enum {
                                existing.protocol = DeviceProtocol::Dual;
                            }
                            if rssi.is_some() {
                                existing.rssi = rssi;
                            }
                            existing.last_seen = now_epoch_secs();
                        } else {
                            let formatted = format_mac(&mac);
                            let display = if name.is_empty() {
                                formatted.clone()
                            } else {
                                name.clone()
                            };
                            let is_unnamed =
                                DiscoveredDevice::compute_is_unnamed(&display, &mac);
                            st.devices.insert(
                                mac.clone(),
                                DiscoveredDevice {
                                    address: mac,
                                    formatted_mac: formatted,
                                    name: display,
                                    protocol: proto_enum,
                                    rssi,
                                    is_connectable: true,
                                    is_paired: false,
                                    is_unnamed,
                                    device_id: dev_id,
                                    category: infer_category(&name, false, &cats, None),
                                    battery_hint: None,
                                    manufacturer_id: None,
                                    last_seen: now_epoch_secs(),
                                },
                            );
                        }
                    }
                    Ok(())
                },
            ));

            let r_upd = self.running.clone();
            let st_upd = self.state.clone();
            let _ = watcher.Updated(&TypedEventHandler::new(
                move |_s: &Option<DeviceWatcher>, upd: &Option<DeviceInformationUpdate>| {
                    if !r_upd.load(Ordering::Acquire) {
                        return Ok(());
                    }
                    let Some(u) = upd else { return Ok(()) };
                    let Ok(p) = u.Properties() else {
                        return Ok(());
                    };
                    let Some(rssi) = prop_i32(&p, "System.Devices.Aep.SignalStrength") else {
                        return Ok(());
                    };
                    let dev_id = u.Id().map(|s| s.to_string_lossy()).unwrap_or_default();
                    if let Ok(mut st) = st_upd.lock() {
                        for d in st.devices.values_mut() {
                            if d.device_id == dev_id {
                                d.rssi = Some(rssi);
                                d.last_seen = now_epoch_secs();
                                break;
                            }
                        }
                    }
                    Ok(())
                },
            ));

            if watcher.Start().is_ok() {
                self.state.lock().unwrap().aep_watchers.push(watcher);
            }
        }

        // 3. Throttled UI emission + auto-stop timer
        let running_emit = self.running.clone();
        let state_emit = self.state.clone();
        let dur = Duration::from_secs(duration_secs.max(3));
        tokio::spawn(async move {
            let started = std::time::Instant::now();
            let mut interval = tokio::time::interval(Duration::from_millis(250));
            while running_emit.load(Ordering::Acquire) {
                interval.tick().await;
                let snap = {
                    let st = state_emit.lock().unwrap();
                    let list: Vec<DiscoveredDevice> = st.devices.values().cloned().collect();
                    deduplicate_scan_results(&list, &st.paired_names)
                };
                let _ = results_tx.send(snap);
                if started.elapsed() >= dur {
                    break;
                }
            }
            // Stop watchers if we hit timeout while still running
            if running_emit.swap(false, Ordering::AcqRel) {
                let mut st = state_emit.lock().unwrap();
                if let Some(w) = st.ble_watcher.take() {
                    let _ = w.Stop();
                }
                for w in st.aep_watchers.drain(..) {
                    if let Ok(status) = w.Status() {
                        if status == DeviceWatcherStatus::Started
                            || status == DeviceWatcherStatus::EnumerationCompleted
                        {
                            let _ = w.Stop();
                        }
                    }
                }
                let _ = finished_tx.send(());
            }
        });
    }

    pub fn stop(&self, finished_tx: Option<&mpsc::UnboundedSender<()>>) {
        let was_running = self.running.swap(false, Ordering::AcqRel);
        let mut st = self.state.lock().unwrap();
        if let Some(w) = st.ble_watcher.take() {
            let _ = w.Stop();
        }
        for w in st.aep_watchers.drain(..) {
            if let Ok(status) = w.Status() {
                if status == DeviceWatcherStatus::Started
                    || status == DeviceWatcherStatus::EnumerationCompleted
                {
                    let _ = w.Stop();
                }
            }
        }
        drop(st);
        if was_running {
            if let Some(tx) = finished_tx {
                let _ = tx.send(());
            }
        }
    }
}

// ---------------------------------------------------------------------------
// WinRT Custom Pairing & Unpairing
// ---------------------------------------------------------------------------

pub async fn pair_discovered_device(device: DiscoveredDevice) -> (bool, String) {
    tokio::task::spawn_blocking(move || {
        let mut dev_info: Option<DeviceInformation> = None;
        if !device.device_id.is_empty() {
            let id = HSTRING::from(&device.device_id);
            if let Ok(op) = DeviceInformation::CreateFromIdAsync(&id) {
                dev_info = op.get().ok();
            }
        }

        if dev_info.is_none() {
            if let Some(addr_u64) = mac_to_u64(&device.address) {
                if matches!(device.protocol, DeviceProtocol::Ble | DeviceProtocol::Dual) {
                    if let Ok(op) = BluetoothLEDevice::FromBluetoothAddressAsync(addr_u64) {
                        if let Ok(ble) = op.get() {
                            dev_info = ble.DeviceInformation().ok();
                            let _ = ble.Close();
                        }
                    }
                }
                if dev_info.is_none() {
                    if let Ok(op) = BluetoothDevice::FromBluetoothAddressAsync(addr_u64) {
                        if let Ok(bt) = op.get() {
                            dev_info = bt.DeviceInformation().ok();
                            let _ = bt.Close();
                        }
                    }
                }
            }
        }

        let Some(di) = dev_info else {
            return (
                false,
                "无法定位目标设备的 Windows 配对句柄，请确保设备处于可发现配对模式".to_string(),
            );
        };
        let Ok(pairing) = di.Pairing() else {
            return (false, "无法访问设备配对接口".to_string());
        };
        if pairing.IsPaired().unwrap_or(false) {
            return (true, "设备已配对".to_string());
        }
        let Ok(custom) = pairing.Custom() else {
            return (false, "无法获取自定义配对接口".to_string());
        };

        let handler = TypedEventHandler::new(
            move |_s, args: &Option<DevicePairingRequestedEventArgs>| {
                if let Some(a) = args {
                    if a.PairingKind().ok() == Some(DevicePairingKinds::ProvidePin) {
                        let _ = a.AcceptWithPin(&HSTRING::from("0000"));
                    } else {
                        let _ = a.Accept();
                    }
                }
                Ok(())
            },
        );
        let token = custom.PairingRequested(&handler).ok();
        let kinds = DevicePairingKinds::ConfirmOnly
            | DevicePairingKinds::ConfirmPinMatch
            | DevicePairingKinds::ProvidePin;
        let res = custom.PairAsync(kinds).and_then(|op| op.get());
        if let Some(tok) = token {
            let _ = custom.RemovePairingRequested(tok);
        }

        match res {
            Ok(r) => match r.Status() {
                Ok(DevicePairingResultStatus::Paired)
                | Ok(DevicePairingResultStatus::AlreadyPaired) => (true, "配对成功".to_string()),
                Ok(st) => (false, format!("配对失败 ({:?})", st)),
                Err(e) => (false, format!("配对状态异常: {}", e)),
            },
            Err(e) => (false, format!("配对异常: {}", e)),
        }
    })
    .await
    .unwrap_or_else(|e| (false, format!("配对任务异常: {}", e)))
}

pub async fn unpair_device(device: BluetoothDeviceInfo) -> (bool, String) {
    tokio::task::spawn_blocking(move || {
        let mut ids = Vec::new();
        if !device.device_id.is_empty() {
            ids.push(device.device_id.clone());
        }
        if !device.ble_device_id.is_empty() && device.ble_device_id != device.device_id {
            ids.push(device.ble_device_id.clone());
        }
        if ids.is_empty() {
            return (false, "缺少设备 WinRT 句柄".to_string());
        }
        let mut any_ok = false;
        let mut last_msg = "取消配对失败".to_string();
        for id in ids {
            let hs = HSTRING::from(&id);
            if let Ok(op) = DeviceInformation::CreateFromIdAsync(&hs) {
                if let Ok(di) = op.get() {
                    if let Ok(pairing) = di.Pairing() {
                        if let Ok(uop) = pairing.UnpairAsync() {
                            if let Ok(res) = uop.get() {
                                match res.Status() {
                                    Ok(DeviceUnpairingResultStatus::Unpaired)
                                    | Ok(DeviceUnpairingResultStatus::AlreadyUnpaired) => {
                                        any_ok = true;
                                    }
                                    Ok(st) => last_msg = format!("取消配对失败 ({:?})", st),
                                    Err(e) => last_msg = format!("取消配对异常: {}", e),
                                }
                            }
                        }
                    }
                }
            }
        }
        if any_ok {
            (true, "已取消配对".to_string())
        } else {
            (false, last_msg)
        }
    })
    .await
    .unwrap_or_else(|e| (false, format!("取消配对异常: {}", e)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::DeviceCategory;

    fn mk(addr: &str, name: &str, proto: DeviceProtocol, rssi: Option<i32>, ts: f64, dev_id: &str) -> DiscoveredDevice {
        DiscoveredDevice {
            address: normalize_mac(addr),
            formatted_mac: format_mac(addr),
            name: name.to_string(),
            protocol: proto,
            rssi,
            is_connectable: true,
            is_paired: false,
            is_unnamed: DiscoveredDevice::compute_is_unnamed(name, addr),
            device_id: dev_id.to_string(),
            category: DeviceCategory::Other,
            battery_hint: None,
            manufacturer_id: None,
            last_seen: ts,
        }
    }

    #[test]
    fn test_ble_rpa_and_le_prefix_helpers() {
        assert!(is_ble_rpa("5DB11E3502E6"));
        assert!(is_ble_rpa("4FCAFA50AFC3"));
        assert!(!is_ble_rpa("001122334455"));
        assert!(!is_ble_rpa("C45566778899"));

        assert_eq!(strip_le_companion_prefix("LE-StudioHeadset").as_deref(), Some("StudioHeadset"));
        assert_eq!(strip_le_companion_prefix("LE_WH-1000XM5").as_deref(), Some("WH-1000XM5"));
        assert_eq!(strip_le_companion_prefix("LE-P-QC Earbuds").as_deref(), Some("QC Earbuds"));
        assert_eq!(strip_le_companion_prefix("BLE-Mouse").as_deref(), Some("Mouse"));
        assert_eq!(strip_le_companion_prefix("Lenovo Mouse"), None);
    }

    #[test]
    fn test_deduplicate_scan_results_collapses_rpas_and_paired_le_beacons() {
        let now = 1000.0;
        let raw = vec![
            mk("5D0000000001", "LE-PairedBuds", DeviceProtocol::Ble, Some(-35), now, ""),
            mk("550000000002", "LE-PairedBuds", DeviceProtocol::Ble, Some(-36), now, ""),
            mk("4F0000000001", "LE-StudioEarbuds", DeviceProtocol::Ble, Some(-32), now - 10.0, ""),
            mk("5A0000000002", "LE-StudioEarbuds", DeviceProtocol::Ble, Some(-38), now, "aep-fresh"),
            mk("6B0000000003", "LE-StudioEarbuds", DeviceProtocol::Ble, Some(-50), now, ""),
            mk("001122334455", "Studio Cans", DeviceProtocol::Classic, None, now, "classic-aep"),
            mk("5E0000000099", "LE-Studio Cans", DeviceProtocol::Ble, Some(-40), now, ""),
            mk("001122000001", "JBL Flip", DeviceProtocol::Classic, Some(-45), now, ""),
            mk("001122000002", "JBL Flip", DeviceProtocol::Classic, Some(-60), now, ""),
        ];
        let paired: HashSet<String> = ["PairedBuds".to_string()].into_iter().collect();
        let deduped = deduplicate_scan_results(&raw, &paired);
        let names: Vec<&str> = deduped.iter().map(|d| d.name.as_str()).collect();

        assert!(!names.contains(&"LE-PairedBuds"));
        assert_eq!(names.iter().filter(|&&n| n == "LE-StudioEarbuds").count(), 1);
        assert_eq!(names.iter().filter(|&&n| n == "Studio Cans").count(), 1);
        assert!(!names.contains(&"LE-Studio Cans"));
        assert_eq!(names.iter().filter(|&&n| n == "JBL Flip").count(), 2);

        let eb = deduped.iter().find(|d| d.name == "LE-StudioEarbuds").unwrap();
        assert_eq!(eb.address, "5A0000000002");

        let cans = deduped.iter().find(|d| d.name == "Studio Cans").unwrap();
        assert_eq!(cans.address, "001122334455");
        assert_eq!(cans.protocol, DeviceProtocol::Dual);
        assert_eq!(cans.rssi, Some(-40));
    }
}
