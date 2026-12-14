//! Four-layer Bluetooth battery & vendor telemetry fusion engine.
//! Layers: Vendor RFCOMM -> Passive BLE Adv -> Win32 SetupAPI PnP -> WinRT BLE GATT (0x180F).

use crate::core::vendors::{parse_ble_vendor_advertisement, VendorProtocolRegistry, VendorTelemetry};
use crate::core::win32_bt::read_pnp_batteries;
use crate::models::{
    mac_to_u64, normalize_mac, now_epoch_secs, BatteryInfo, BatterySource, BluetoothDeviceInfo,
    DeviceProtocol,
};
use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::Mutex;
use windows::Devices::Bluetooth::GenericAttributeProfile::{
    GattCharacteristicUuids, GattCommunicationStatus, GattServiceUuids,
};
use windows::Devices::Bluetooth::{BluetoothCacheMode, BluetoothLEDevice};
use windows::Storage::Streams::DataReader;

pub async fn read_ble_gatt_battery(mac: &str) -> Option<BatteryInfo> {
    let addr_u64 = mac_to_u64(mac)?;
    tokio::time::timeout(
        Duration::from_millis(3500),
        tokio::task::spawn_blocking(move || -> Option<BatteryInfo> {
            let ble_dev = BluetoothLEDevice::FromBluetoothAddressAsync(addr_u64)
                .ok()?
                .get()
                .ok()?;
            let bat_svc_uuid = GattServiceUuids::Battery().ok()?;
            let mut svc_res = ble_dev
                .GetGattServicesForUuidWithCacheModeAsync(bat_svc_uuid, BluetoothCacheMode::Cached)
                .ok()?
                .get()
                .ok()?;
            if svc_res.Status().ok() != Some(GattCommunicationStatus::Success)
                || svc_res.Services().ok()?.Size().unwrap_or(0) == 0
            {
                svc_res = ble_dev
                    .GetGattServicesForUuidWithCacheModeAsync(
                        bat_svc_uuid,
                        BluetoothCacheMode::Uncached,
                    )
                    .ok()?
                    .get()
                    .ok()?;
            }
            if svc_res.Status().ok() != Some(GattCommunicationStatus::Success) {
                let _ = ble_dev.Close();
                return None;
            }
            let services = svc_res.Services().ok()?;
            if services.Size().unwrap_or(0) == 0 {
                let _ = ble_dev.Close();
                return None;
            }
            let service = services.GetAt(0).ok()?;
            let result = (|| -> Option<BatteryInfo> {
                let bat_char_uuid = GattCharacteristicUuids::BatteryLevel().ok()?;
                let char_res = service
                    .GetCharacteristicsForUuidWithCacheModeAsync(
                        bat_char_uuid,
                        BluetoothCacheMode::Cached,
                    )
                    .ok()?
                    .get()
                    .ok()?;
                if char_res.Status().ok() != Some(GattCommunicationStatus::Success) {
                    return None;
                }
                let chars = char_res.Characteristics().ok()?;
                if chars.Size().unwrap_or(0) == 0 {
                    return None;
                }
                let ch = chars.GetAt(0).ok()?;
                let mut read_res = ch
                    .ReadValueWithCacheModeAsync(BluetoothCacheMode::Uncached)
                    .ok()?
                    .get()
                    .ok()?;
                if read_res.Status().ok() != Some(GattCommunicationStatus::Success) {
                    read_res = ch
                        .ReadValueWithCacheModeAsync(BluetoothCacheMode::Cached)
                        .ok()?
                        .get()
                        .ok()?;
                }
                if read_res.Status().ok() != Some(GattCommunicationStatus::Success) {
                    return None;
                }
                let val = read_res.Value().ok()?;
                if val.Length().unwrap_or(0) < 1 {
                    return None;
                }
                let reader = DataReader::FromBuffer(&val).ok()?;
                let lvl = reader.ReadByte().ok()?;
                if lvl <= 100 {
                    return Some(BatteryInfo {
                        level: Some(lvl),
                        source: BatterySource::Gatt,
                        protocol_label: "BLE GATT".to_string(),
                        updated_at: now_epoch_secs(),
                        ..Default::default()
                    });
                }
                None
            })();
            let _ = service.Close();
            let _ = ble_dev.Close();
            result
        }),
    )
    .await
    .ok()
    .and_then(|r| r.ok())
    .flatten()
}

#[derive(Debug, Default)]
struct GattBackoff {
    failures: u32,
    next_retry_at: Option<Instant>,
}

pub struct BatteryMonitor {
    pub vendors: Arc<VendorProtocolRegistry>,
    cache: Mutex<HashMap<String, BatteryInfo>>,
    adv_cache: Mutex<HashMap<String, BatteryInfo>>,
    gatt_backoff: Mutex<HashMap<String, GattBackoff>>,
}

impl BatteryMonitor {
    pub fn new() -> Self {
        Self {
            vendors: Arc::new(VendorProtocolRegistry::new()),
            cache: Mutex::new(HashMap::new()),
            adv_cache: Mutex::new(HashMap::new()),
            gatt_backoff: Mutex::new(HashMap::new()),
        }
    }

    pub async fn record_advertisement(
        &self,
        mac: &str,
        company_id: Option<u16>,
        payload: &[u8],
        service_data_map: &HashMap<u16, Vec<u8>>,
    ) -> Option<BatteryInfo> {
        let info = parse_ble_vendor_advertisement(company_id, payload, service_data_map)?;
        let norm = normalize_mac(mac);
        self.adv_cache.lock().await.insert(norm.clone(), info.clone());
        let mut cache = self.cache.lock().await;
        let replace = match cache.get(&norm) {
            None => true,
            Some(prev) => prev.source != BatterySource::VendorSpp || !prev.has_tws_detail(),
        };
        if replace {
            cache.insert(norm, info.clone());
        }
        Some(info)
    }

    pub async fn reset_backoff(&self) {
        self.gatt_backoff.lock().await.clear();
        self.vendors.reset_backoff().await;
    }

    pub async fn refresh_all(
        &self,
        devices: &[BluetoothDeviceInfo],
        allow_gatt_probe: bool,
        allow_vendor_probe: bool,
    ) -> (HashMap<String, BatteryInfo>, HashMap<String, VendorTelemetry>) {
        let pnp_fut = tokio::task::spawn_blocking(read_pnp_batteries);

        let vendor_handles: Vec<_> = if allow_vendor_probe {
            devices
                .iter()
                .map(|d| {
                    let v = self.vendors.clone();
                    let dev = d.clone();
                    tokio::spawn(async move {
                        let mac = dev.address.clone();
                        let res = v.probe_device(&dev, false).await;
                        (mac, res)
                    })
                })
                .collect()
        } else {
            Vec::new()
        };

        let pnp_entries = pnp_fut.await.unwrap_or_default();
        let mut vendor_results = Vec::with_capacity(vendor_handles.len());
        for h in vendor_handles {
            if let Ok(pair) = h.await {
                vendor_results.push(pair);
            }
        }

        let mut merged: HashMap<String, BatteryInfo> = HashMap::new();
        let mut telemetry_map: HashMap<String, VendorTelemetry> = HashMap::new();

        // Layer 1: PnP baseline
        {
            let mut cache = self.cache.lock().await;
            for (mac, entry) in pnp_entries {
                let info = BatteryInfo {
                    level: Some(entry.battery),
                    source: BatterySource::Pnp,
                    protocol_label: "PnP".to_string(),
                    updated_at: now_epoch_secs(),
                    ..Default::default()
                };
                merged.insert(mac.clone(), info.clone());
                cache.insert(mac, info);
            }
        }

        // Layer 2: Fresh BLE Vendor Advertisements (<= 120s)
        {
            let now = now_epoch_secs();
            let adv_snap = self.adv_cache.lock().await.clone();
            let mut cache = self.cache.lock().await;
            for (mac, adv_info) in adv_snap {
                if (now - adv_info.updated_at) <= 120.0 {
                    merged.insert(mac.clone(), adv_info.clone());
                    cache.insert(mac, adv_info);
                }
            }
        }

        // Layer 3: Vendor RFCOMM telemetry (Huawei, Bose, Sony, Samsung, Soundcore)
        {
            let mut cache = self.cache.lock().await;
            for (mac, res) in vendor_results {
                if let Some(tel) = res {
                    if let Some(ref bat) = tel.battery {
                        merged.insert(mac.clone(), bat.clone());
                        cache.insert(mac.clone(), bat.clone());
                    }
                    telemetry_map.insert(mac, tel);
                }
            }
        }

        // Layer 4: WinRT BLE GATT 0x180F fallback
        if allow_gatt_probe {
            let now_inst = Instant::now();
            let mut targets = Vec::new();
            {
                let bo_map = self.gatt_backoff.lock().await;
                for dev in devices {
                    if !matches!(dev.protocol, DeviceProtocol::Ble | DeviceProtocol::Dual) {
                        continue;
                    }
                    if !dev.is_connected() {
                        continue;
                    }
                    if merged
                        .get(&dev.address)
                        .map(|b| b.has_tws_detail())
                        .unwrap_or(false)
                    {
                        continue;
                    }
                    if merged.contains_key(&dev.address) {
                        continue;
                    }
                    if let Some(bo) = bo_map.get(&dev.address) {
                        if bo.next_retry_at.map(|t| now_inst < t).unwrap_or(false) {
                            continue;
                        }
                    }
                    targets.push(dev.address.clone());
                }
            }

            if !targets.is_empty() {
                let mut gatt_handles = Vec::with_capacity(targets.len());
                for mac in targets {
                    gatt_handles.push(tokio::spawn(async move {
                        let res = read_ble_gatt_battery(&mac).await;
                        (mac, res)
                    }));
                }
                for h in gatt_handles {
                    if let Ok((mac, res)) = h.await {
                        if let Some(bat) = res {
                            merged.insert(mac.clone(), bat.clone());
                            self.cache.lock().await.insert(mac.clone(), bat);
                            self.gatt_backoff.lock().await.remove(&mac);
                        } else {
                            let mut bo_map = self.gatt_backoff.lock().await;
                            let bo = bo_map.entry(mac).or_default();
                            bo.failures = bo.failures.saturating_add(1);
                            let delay = (15u64.saturating_mul(1u64 << (bo.failures - 1).min(5)))
                                .min(300);
                            bo.next_retry_at = Some(Instant::now() + Duration::from_secs(delay));
                        }
                    }
                }
            }
        }

        // Preserve cached reading for devices without fresh reading
        {
            let cache = self.cache.lock().await;
            for dev in devices {
                if !merged.contains_key(&dev.address) {
                    if let Some(prev) = cache.get(&dev.address) {
                        merged.insert(dev.address.clone(), prev.clone());
                    }
                }
            }
        }

        (merged, telemetry_map)
    }
}
