//! Fast one-click Bluetooth connect / disconnect engine (Core Audio KS + IPolicyConfig + Classic + BLE).

use crate::core::win32_bt::{
    enumerate_bt_audio_endpoints, ks_audio_connect_disconnect, set_default_audio_endpoint,
    toggle_classic_services,
};
use crate::models::{mac_to_u64, normalize_mac, BluetoothDeviceInfo, DeviceProtocol};
use std::collections::HashMap;
use std::time::Duration;
use tokio::sync::Mutex;
use windows::Devices::Bluetooth::{BluetoothCacheMode, BluetoothLEDevice};

struct HeldBleHandle(BluetoothLEDevice);
unsafe impl Send for HeldBleHandle {}
unsafe impl Sync for HeldBleHandle {}

pub struct BluetoothConnector {
    ble_handles: Mutex<HashMap<String, HeldBleHandle>>,
}

impl BluetoothConnector {
    pub fn new() -> Self {
        Self {
            ble_handles: Mutex::new(HashMap::new()),
        }
    }

    pub async fn connect(
        &self,
        device: &BluetoothDeviceInfo,
        auto_switch_audio: bool,
    ) -> (bool, String) {
        let mac = normalize_mac(&device.address);

        // 1. Audio devices -> KS ONESHOT_RECONNECT
        if device.is_audio || !device.audio_endpoint_id.is_empty() {
            let mac_c = mac.clone();
            let (ok, msg) = tokio::task::spawn_blocking(move || {
                ks_audio_connect_disconnect(&mac_c, true)
            })
            .await
            .unwrap_or((false, "KS task error".to_string()));

            if ok {
                if auto_switch_audio {
                    self.wait_and_switch_audio(&mac, &device.audio_endpoint_id)
                        .await;
                }
                return (true, "已发起秒连".to_string());
            }

            let mac_fb = mac.clone();
            let fb_ok = tokio::task::spawn_blocking(move || {
                toggle_classic_services(&mac_fb, true, true)
            })
            .await
            .unwrap_or(false);
            if fb_ok {
                if auto_switch_audio {
                    self.wait_and_switch_audio(&mac, &device.audio_endpoint_id)
                        .await;
                }
                return (true, "已通过蓝牙音频服务连接".to_string());
            }
            return (false, format!("连接失败: {}", msg));
        }

        // 2. BLE-only devices -> WinRT BluetoothLEDevice uncached GATT open
        if device.protocol == DeviceProtocol::Ble {
            return self.connect_ble(&mac).await;
        }

        // 3. Classic non-audio / dual fallback
        let mac_cl = mac.clone();
        let ok = tokio::task::spawn_blocking(move || toggle_classic_services(&mac_cl, true, false))
            .await
            .unwrap_or(false);
        if ok {
            return (true, "已发起连接".to_string());
        }
        if device.protocol == DeviceProtocol::Dual {
            return self.connect_ble(&mac).await;
        }
        (
            false,
            "设备未响应连接请求，请确认设备已开机并在范围内".to_string(),
        )
    }

    pub async fn disconnect(&self, device: &BluetoothDeviceInfo) -> (bool, String) {
        let mac = normalize_mac(&device.address);

        if let Some(held) = self.ble_handles.lock().await.remove(&mac) {
            let _ = held.0.Close();
        }

        if device.is_audio || !device.audio_endpoint_id.is_empty() {
            let mac_c = mac.clone();
            let (ok, msg) = tokio::task::spawn_blocking(move || {
                ks_audio_connect_disconnect(&mac_c, false)
            })
            .await
            .unwrap_or((false, "KS task error".to_string()));
            if ok {
                return (true, "已断开连接".to_string());
            }
            let mac_fb = mac.clone();
            let fb_ok = tokio::task::spawn_blocking(move || {
                toggle_classic_services(&mac_fb, false, true)
            })
            .await
            .unwrap_or(false);
            return if fb_ok {
                (true, "已断开蓝牙音频服务".to_string())
            } else {
                (false, format!("断开失败: {}", msg))
            };
        }

        if device.protocol == DeviceProtocol::Ble {
            return (true, "已释放 BLE 连接会话".to_string());
        }

        let mac_cl = mac.clone();
        let ok =
            tokio::task::spawn_blocking(move || toggle_classic_services(&mac_cl, false, false))
                .await
                .unwrap_or(false);
        if ok {
            (true, "已断开连接".to_string())
        } else {
            (false, "该设备暂不支持主动断开".to_string())
        }
    }

    async fn connect_ble(&self, mac: &str) -> (bool, String) {
        let Some(addr_u64) = mac_to_u64(mac) else {
            return (false, "无效的 MAC 地址".to_string());
        };
        let res = tokio::time::timeout(
            Duration::from_secs(6),
            tokio::task::spawn_blocking(move || -> Result<(HeldBleHandle, u32), String> {
                let ble_dev = BluetoothLEDevice::FromBluetoothAddressAsync(addr_u64)
                    .map_err(|e| e.to_string())?
                    .get()
                    .map_err(|e| e.to_string())?;
                let svcs_res = ble_dev
                    .GetGattServicesWithCacheModeAsync(BluetoothCacheMode::Uncached)
                    .map_err(|e| e.to_string())?
                    .get()
                    .map_err(|e| e.to_string())?;
                let count = svcs_res
                    .Services()
                    .ok()
                    .and_then(|s| s.Size().ok())
                    .unwrap_or(0);
                Ok((HeldBleHandle(ble_dev), count))
            }),
        )
        .await;

        match res {
            Ok(Ok(Ok((handle, count)))) => {
                let mut map = self.ble_handles.lock().await;
                if let Some(old) = map.insert(mac.to_string(), handle) {
                    let _ = old.0.Close();
                }
                if count > 0 {
                    (true, "BLE 设备已连接".to_string())
                } else {
                    (true, "已发送 BLE 连接请求".to_string())
                }
            }
            Ok(Ok(Err(e))) => (false, format!("BLE 连接失败: {}", e)),
            Ok(Err(e)) => (false, format!("BLE 任务异常: {}", e)),
            Err(_) => (false, "BLE 连接超时，请唤醒设备后重试".to_string()),
        }
    }

    async fn wait_and_switch_audio(&self, mac: &str, fallback_ep_id: &str) {
        for _ in 0..10 {
            tokio::time::sleep(Duration::from_millis(450)).await;
            let eps = tokio::task::spawn_blocking(enumerate_bt_audio_endpoints)
                .await
                .unwrap_or_default();
            let active: Vec<_> = eps
                .into_iter()
                .filter(|e| e.mac == mac && e.is_active)
                .collect();
            if !active.is_empty() {
                let chosen = active
                    .iter()
                    .find(|e| e.adapter_device_id.to_ascii_lowercase().contains("0000110b"))
                    .unwrap_or(&active[0]);
                let ep_id = chosen.endpoint_id.clone();
                let _ = tokio::task::spawn_blocking(move || set_default_audio_endpoint(&ep_id)).await;
                return;
            }
        }
        if !fallback_ep_id.is_empty() {
            let ep_id = fallback_ep_id.to_string();
            let _ = tokio::task::spawn_blocking(move || set_default_audio_endpoint(&ep_id)).await;
        }
    }

    pub async fn close_all(&self) {
        let mut map = self.ble_handles.lock().await;
        for (_, h) in map.drain() {
            let _ = h.0.Close();
        }
    }
}
