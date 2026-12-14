//! Unified registry dispatching RFCOMM & BLE vendor protocols across mainstream TWS brands.

pub mod apple;
pub mod bose;
pub mod huawei;
pub mod misc;
pub mod samsung;
pub mod sony;

use crate::core::rfcomm::{discover_rfcomm_uuids, RfcommPool};
use crate::core::vendors::apple::parse_apple_continuity;
use crate::core::vendors::bose::BoseBmapProtocol;
use crate::core::vendors::huawei::HuaweiFreeBudsProtocol;
use crate::core::vendors::misc::{
    parse_google_fast_pair_service_data, parse_xiaomi_ble_battery, AnkerSoundcoreProtocol,
    FAST_PAIR_SERVICE_UUID,
};
use crate::core::vendors::samsung::SamsungGalaxyBudsProtocol;
use crate::core::vendors::sony::SonyMdrProtocol;
use crate::models::{normalize_mac, AncMode, BatteryInfo, BluetoothDeviceInfo, DeviceProtocol};
use std::collections::{HashMap, HashSet};
use std::sync::Arc;
use std::time::Instant;
use tokio::sync::Mutex;

#[derive(Debug, Clone)]
pub struct VendorTelemetry {
    pub vendor_key: String,
    pub vendor_label: String,
    pub battery: Option<BatteryInfo>,
    pub anc_mode: AncMode,
    pub supports_anc: bool,
    pub supported_anc_modes: Vec<AncMode>,
    pub model_hint: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum VendorKind {
    Huawei,
    Bose,
    Sony,
    Samsung,
    Soundcore,
}

#[derive(Debug, Default)]
struct BackoffState {
    failures: u32,
    next_retry_at: Option<Instant>,
}

pub fn parse_ble_vendor_advertisement(
    company_id: Option<u16>,
    manufacturer_data: &[u8],
    service_data_map: &HashMap<u16, Vec<u8>>,
) -> Option<BatteryInfo> {
    if let Some(cid) = company_id {
        if !manufacturer_data.is_empty() {
            if let Some(apple) = parse_apple_continuity(cid, manufacturer_data) {
                return Some(apple);
            }
            if let Some(xiaomi) = parse_xiaomi_ble_battery(cid, manufacturer_data) {
                return Some(xiaomi);
            }
        }
    }
    if let Some(fp_raw) = service_data_map.get(&FAST_PAIR_SERVICE_UUID) {
        if let Some(fp) = parse_google_fast_pair_service_data(fp_raw) {
            return Some(fp);
        }
    }
    None
}

pub struct VendorProtocolRegistry {
    huawei: HuaweiFreeBudsProtocol,
    bose: BoseBmapProtocol,
    sony: SonyMdrProtocol,
    samsung: SamsungGalaxyBudsProtocol,
    soundcore: AnkerSoundcoreProtocol,
    uuid_cache: Mutex<HashMap<String, HashSet<String>>>,
    matched: Mutex<HashMap<String, Option<VendorKind>>>,
    telemetry_cache: Mutex<HashMap<String, VendorTelemetry>>,
    backoff: Mutex<HashMap<String, BackoffState>>,
    device_locks: Mutex<HashMap<String, Arc<Mutex<()>>>>,
    pool: RfcommPool,
}

impl VendorProtocolRegistry {
    pub fn new() -> Self {
        Self {
            huawei: HuaweiFreeBudsProtocol::new(),
            bose: BoseBmapProtocol::new(),
            sony: SonyMdrProtocol::new(),
            samsung: SamsungGalaxyBudsProtocol,
            soundcore: AnkerSoundcoreProtocol,
            uuid_cache: Mutex::new(HashMap::new()),
            matched: Mutex::new(HashMap::new()),
            telemetry_cache: Mutex::new(HashMap::new()),
            backoff: Mutex::new(HashMap::new()),
            device_locks: Mutex::new(HashMap::new()),
            pool: RfcommPool::new(),
        }
    }

    pub async fn close_device(&self, mac: &str) {
        self.pool.drop_device(mac).await;
    }

    pub async fn close_all(&self) {
        self.pool.close_all().await;
    }

    pub async fn reset_backoff(&self) {
        self.backoff.lock().await.clear();
    }

    async fn lock_for(&self, mac: &str) -> Arc<Mutex<()>> {
        let norm = normalize_mac(mac);
        let mut map = self.device_locks.lock().await;
        map.entry(norm)
            .or_insert_with(|| Arc::new(Mutex::new(())))
            .clone()
    }

    fn meta_for(&self, kind: VendorKind, device: &BluetoothDeviceInfo) -> VendorTelemetry {
        match kind {
            VendorKind::Huawei => VendorTelemetry {
                vendor_key: "huawei".into(),
                vendor_label: "Huawei SPP".into(),
                battery: None,
                anc_mode: AncMode::Unknown,
                supports_anc: true,
                supported_anc_modes: self.huawei.supported_modes_for(device),
                model_hint: String::new(),
            },
            VendorKind::Bose => VendorTelemetry {
                vendor_key: "bose".into(),
                vendor_label: "Bose BMAP".into(),
                battery: None,
                anc_mode: AncMode::Unknown,
                supports_anc: true,
                supported_anc_modes: self.bose.supported_modes_for(device),
                model_hint: String::new(),
            },
            VendorKind::Sony => VendorTelemetry {
                vendor_key: "sony".into(),
                vendor_label: "Sony MDR".into(),
                battery: None,
                anc_mode: AncMode::Unknown,
                supports_anc: true,
                supported_anc_modes: vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
                model_hint: String::new(),
            },
            VendorKind::Samsung => VendorTelemetry {
                vendor_key: "samsung".into(),
                vendor_label: "Galaxy Buds".into(),
                battery: None,
                anc_mode: AncMode::Unknown,
                supports_anc: true,
                supported_anc_modes: vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
                model_hint: String::new(),
            },
            VendorKind::Soundcore => VendorTelemetry {
                vendor_key: "soundcore".into(),
                vendor_label: "Soundcore SPP".into(),
                battery: None,
                anc_mode: AncMode::Unknown,
                supports_anc: true,
                supported_anc_modes: vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
                model_hint: String::new(),
            },
        }
    }

    async fn resolve_kind(&self, device: &BluetoothDeviceInfo) -> Option<VendorKind> {
        let mac = normalize_mac(&device.address);
        if let Some(&cached) = self.matched.lock().await.get(&mac) {
            return cached;
        }
        if device.protocol == DeviceProtocol::Ble && !device.is_audio {
            self.matched.lock().await.insert(mac, None);
            return None;
        }

        let uuids = {
            let cached = self.uuid_cache.lock().await.get(&mac).cloned();
            if let Some(u) = cached {
                u
            } else {
                let discovered = discover_rfcomm_uuids(&mac).await;
                self.uuid_cache.lock().await.insert(mac.clone(), discovered.clone());
                discovered
            }
        };

        let found = if self.huawei.matches(device, &uuids) {
            Some(VendorKind::Huawei)
        } else if self.bose.matches(device, &uuids) {
            Some(VendorKind::Bose)
        } else if self.sony.matches(device, &uuids) {
            Some(VendorKind::Sony)
        } else if self.samsung.matches(device, &uuids) {
            Some(VendorKind::Samsung)
        } else if self.soundcore.matches(device, &uuids) {
            Some(VendorKind::Soundcore)
        } else {
            None
        };

        self.matched.lock().await.insert(mac, found);
        found
    }

    pub async fn probe_device(
        &self,
        device: &BluetoothDeviceInfo,
        force: bool,
    ) -> Option<VendorTelemetry> {
        let mac = normalize_mac(&device.address);
        let kind = self.resolve_kind(device).await?;

        if !device.is_connected() {
            self.pool.drop_device(&mac).await;
            if let Some(cached) = self.telemetry_cache.lock().await.get(&mac).cloned() {
                return Some(cached);
            }
            return Some(self.meta_for(kind, device));
        }

        let now = Instant::now();
        if !force {
            let bo_map = self.backoff.lock().await;
            if let Some(bo) = bo_map.get(&mac) {
                if bo.next_retry_at.map(|t| now < t).unwrap_or(false) {
                    return self.telemetry_cache.lock().await.get(&mac).cloned();
                }
            }
        }

        let dev_lock = self.lock_for(&mac).await;
        let _guard = dev_lock.lock().await;

        let telemetry = match kind {
            VendorKind::Huawei => self.huawei.query_telemetry(device, &self.pool).await,
            VendorKind::Bose => self.bose.query_telemetry(device, &self.pool).await,
            VendorKind::Sony => self.sony.query_telemetry(device, &self.pool).await,
            VendorKind::Samsung => self.samsung.query_telemetry(device, &self.pool).await,
            VendorKind::Soundcore => self.soundcore.query_telemetry(device, &self.pool).await,
        };

        if let Some(tel) = telemetry {
            self.telemetry_cache.lock().await.insert(mac.clone(), tel.clone());
            self.backoff.lock().await.remove(&mac);
            Some(tel)
        } else {
            {
                let mut bo_map = self.backoff.lock().await;
                let entry = bo_map.entry(mac.clone()).or_default();
                entry.failures = entry.failures.saturating_add(1);
                let delay_secs = (20u64.saturating_mul(1u64 << (entry.failures - 1).min(4))).min(180);
                entry.next_retry_at = Some(Instant::now() + std::time::Duration::from_secs(delay_secs));
            }
            if let Some(cached) = self.telemetry_cache.lock().await.get(&mac).cloned() {
                Some(cached)
            } else {
                Some(self.meta_for(kind, device))
            }
        }
    }

    pub async fn set_anc_mode(&self, device: &BluetoothDeviceInfo, mode: AncMode) -> (bool, String) {
        let mac = normalize_mac(&device.address);
        let Some(kind) = self.resolve_kind(device).await else {
            return (false, "当前设备不支持厂商降噪控制协议".to_string());
        };
        let dev_lock = self.lock_for(&mac).await;
        let _guard = dev_lock.lock().await;

        let (ok, msg) = match kind {
            VendorKind::Huawei => self.huawei.set_anc_mode(device, mode, &self.pool).await,
            VendorKind::Bose => self.bose.set_anc_mode(device, mode, &self.pool).await,
            VendorKind::Sony => self.sony.set_anc_mode(device, mode, &self.pool).await,
            VendorKind::Samsung => self.samsung.set_anc_mode(device, mode, &self.pool).await,
            VendorKind::Soundcore => self.soundcore.set_anc_mode(device, mode, &self.pool).await,
        };

        if ok {
            let mut cache = self.telemetry_cache.lock().await;
            if let Some(cached) = cache.get_mut(&mac) {
                cached.anc_mode = mode;
            } else {
                let mut meta = self.meta_for(kind, device);
                meta.anc_mode = mode;
                cache.insert(mac, meta);
            }
        }
        (ok, msg)
    }
}
