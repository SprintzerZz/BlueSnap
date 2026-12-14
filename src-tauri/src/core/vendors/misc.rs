//! Anker Soundcore (RFCOMM), Google Fast Pair (BLE 0xFE2C), and Xiaomi (BLE 0x038F).

use crate::core::rfcomm::RfcommPool;
use crate::core::vendors::VendorTelemetry;
use crate::models::{now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo};
use std::collections::HashSet;
use std::time::Duration;

pub const FAST_PAIR_SERVICE_UUID: u16 = 0xFE2C;
pub const XIAOMI_COMPANY_ID: u16 = 0x038F;

pub const SOUNDCORE_UUIDS: &[&str] = &[
    "011cf5da-0000-1000-8000-00805f9b34fb",
    "0cf12d31-fac3-4553-bd80-d6832e7b32be",
    "00001101-0000-1000-8000-00805f9b34fb",
];
const SOUNDCORE_NAME_HINTS: &[&str] = &[
    "soundcore",
    "anker",
    "liberty ",
    "life q3",
    "life q4",
    "life p3",
    "space one",
    "space a40",
];

pub fn parse_google_fast_pair_service_data(data: &[u8]) -> Option<BatteryInfo> {
    if data.len() < 5 {
        return None;
    }
    let mut idx = 1usize;
    let n = data.len();
    while idx < n {
        let header = data[idx];
        let field_len = ((header >> 4) & 0x0F) as usize;
        let field_type = header & 0x0F;
        idx += 1;
        if idx + field_len > n {
            break;
        }
        if (field_type == 0x03 || field_type == 0x04) && field_len >= 3 {
            let dec = |raw_b: u8| -> (Option<u8>, bool) {
                let chg = (raw_b & 0x80) != 0;
                let val = raw_b & 0x7F;
                ((val <= 100).then_some(val), chg)
            };
            let (left, l_chg) = dec(data[idx]);
            let (right, r_chg) = dec(data[idx + 1]);
            let (case, c_chg) = dec(data[idx + 2]);
            if left.is_some() || right.is_some() || case.is_some() {
                return Some(BatteryInfo {
                    left,
                    right,
                    case,
                    is_charging: l_chg || r_chg,
                    left_charging: l_chg,
                    right_charging: r_chg,
                    case_charging: c_chg,
                    source: BatterySource::Adv,
                    protocol_label: "Fast Pair".to_string(),
                    updated_at: now_epoch_secs(),
                    ..Default::default()
                });
            }
        }
        idx += field_len;
    }
    None
}

pub fn parse_xiaomi_ble_battery(company_id: u16, data: &[u8]) -> Option<BatteryInfo> {
    if company_id != XIAOMI_COMPANY_ID || data.len() < 14 {
        return None;
    }
    if data[0] == 0x01 && data[1] == 0x02 {
        let dec = |v: u8| -> (Option<u8>, bool) {
            if v == 0xFF || (v & 0x7F) > 100 {
                return (None, false);
            }
            (Some(v & 0x7F), (v & 0x80) != 0)
        };
        let (left, l_chg) = dec(data[10]);
        let (right, r_chg) = dec(data[11]);
        let (case, c_chg) = dec(data[12]);
        if left.is_some() || right.is_some() || case.is_some() {
            return Some(BatteryInfo {
                left,
                right,
                case,
                is_charging: l_chg || r_chg,
                left_charging: l_chg,
                right_charging: r_chg,
                case_charging: c_chg,
                source: BatterySource::Adv,
                protocol_label: "Xiaomi BLE".to_string(),
                updated_at: now_epoch_secs(),
                ..Default::default()
            });
        }
    }
    None
}

pub fn build_soundcore_packet(cmd_group: u8, cmd_id: u8, payload: &[u8]) -> Vec<u8> {
    let total_len = (5 + 2 + 2 + payload.len() + 1) as u16;
    let mut body = Vec::with_capacity(total_len as usize);
    body.extend_from_slice(&[0x08, 0xEE, 0x00, 0x00, 0x00, cmd_group, cmd_id]);
    body.extend_from_slice(&total_len.to_le_bytes());
    body.extend_from_slice(payload);
    let checksum: u8 = body.iter().fold(0u8, |acc, &b| acc.wrapping_add(b));
    body.push(checksum);
    body
}

pub fn parse_soundcore_state(raw: &[u8]) -> (Option<BatteryInfo>, AncMode) {
    let marker = [0x09, 0xFF, 0x00, 0x00, 0x01];
    let Some(idx) = raw.windows(marker.len()).position(|w| w == marker) else {
        return (None, AncMode::Unknown);
    };
    if idx + 12 > raw.len() {
        return (None, AncMode::Unknown);
    }
    let pkt = &raw[idx..];
    if pkt[5] != 0x01 || pkt[6] != 0x01 {
        return (None, AncMode::Unknown);
    }
    let p = &pkt[9..pkt.len() - 1];
    if p.len() < 4 {
        return (None, AncMode::Unknown);
    }
    let battery = if p[0] <= 5 {
        Some(BatteryInfo {
            level: Some((p[0] * 20).min(100)),
            is_charging: p.get(1).copied().unwrap_or(0) != 0,
            source: BatterySource::VendorSpp,
            protocol_label: "Soundcore".to_string(),
            updated_at: now_epoch_secs(),
            ..Default::default()
        })
    } else if p[0] <= 100 {
        Some(BatteryInfo {
            level: Some(p[0]),
            source: BatterySource::VendorSpp,
            protocol_label: "Soundcore".to_string(),
            updated_at: now_epoch_secs(),
            ..Default::default()
        })
    } else {
        None
    };
    (battery, AncMode::Unknown)
}

pub struct AnkerSoundcoreProtocol;

impl AnkerSoundcoreProtocol {
    pub fn matches(&self, device: &BluetoothDeviceInfo, rfcomm_uuids: &HashSet<String>) -> bool {
        if SOUNDCORE_UUIDS[..2].iter().any(|u| rfcomm_uuids.contains(*u)) {
            return true;
        }
        let low = device.name.to_ascii_lowercase();
        SOUNDCORE_NAME_HINTS.iter().any(|h| low.contains(h))
    }

    pub async fn query_telemetry(
        &self,
        device: &BluetoothDeviceInfo,
        pool: &RfcommPool,
    ) -> Option<VendorTelemetry> {
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool.acquire(&device.address, SOUNDCORE_UUIDS, &[]).await {
                Ok(sess) => {
                    let pkt = build_soundcore_packet(0x01, 0x01, &[]);
                    match sess.send(&pkt).await {
                        Ok(_) => {
                            let data = sess.drain(1100, 300).await;
                            if !data.is_empty() {
                                raw = data;
                                break;
                            }
                            pool.drop_device(&device.address).await;
                        }
                        Err(_) => {
                            pool.drop_device(&device.address).await;
                        }
                    }
                }
                Err(_) => {
                    pool.drop_device(&device.address).await;
                    if attempt == 0 {
                        tokio::time::sleep(Duration::from_millis(400)).await;
                        continue;
                    }
                    return None;
                }
            }
        }
        let (battery, anc) = parse_soundcore_state(&raw);
        if battery.is_none() && anc == AncMode::Unknown {
            return None;
        }
        Some(VendorTelemetry {
            vendor_key: "soundcore".to_string(),
            vendor_label: "Soundcore SPP".to_string(),
            battery,
            anc_mode: anc,
            supports_anc: true,
            supported_anc_modes: vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
            model_hint: String::new(),
        })
    }

    pub async fn set_anc_mode(
        &self,
        device: &BluetoothDeviceInfo,
        mode: AncMode,
        pool: &RfcommPool,
    ) -> (bool, String) {
        let mode_val = match mode {
            AncMode::Anc => 0x00,
            AncMode::Transparency => 0x01,
            _ => 0x02,
        };
        let mut last_err: Option<String> = None;
        for attempt in 0..2 {
            match pool.acquire(&device.address, SOUNDCORE_UUIDS, &[]).await {
                Ok(sess) => {
                    let pkt = build_soundcore_packet(0x06, 0x81, &[mode_val, 0x00, 0x00, 0x00]);
                    match sess.send(&pkt).await {
                        Ok(_) => {
                            let _ = sess.drain(500, 200).await;
                            last_err = None;
                            break;
                        }
                        Err(e) => {
                            pool.drop_device(&device.address).await;
                            last_err = Some(e);
                            if attempt == 0 {
                                tokio::time::sleep(Duration::from_millis(450)).await;
                            }
                        }
                    }
                }
                Err(e) => {
                    pool.drop_device(&device.address).await;
                    last_err = Some(e);
                    if attempt == 0 {
                        tokio::time::sleep(Duration::from_millis(450)).await;
                    }
                }
            }
        }
        if let Some(err) = last_err {
            return (false, format!("Soundcore 切换失败: {}", err));
        }
        let label = match mode {
            AncMode::Anc => "降噪模式",
            AncMode::Transparency => "通透模式",
            AncMode::Off => "正常模式",
            _ => "未知",
        };
        (true, format!("Soundcore 已切换至{}", label))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_fast_pair_xiaomi_and_soundcore() {
        let fp_raw = [0x00, 0x33, 80, 90 | 0x80, 50];
        let fp = parse_google_fast_pair_service_data(&fp_raw).expect("fast pair");
        assert_eq!(fp.left, Some(80));
        assert_eq!(fp.right, Some(90));
        assert!(fp.right_charging);
        assert_eq!(fp.case, Some(50));

        let mut mi = [0u8; 14];
        mi[0] = 0x01;
        mi[1] = 0x02;
        mi[10] = 70;
        mi[11] = 75;
        mi[12] = 40 | 0x80;
        let mi_bat = parse_xiaomi_ble_battery(XIAOMI_COMPANY_ID, &mi).expect("xiaomi");
        assert_eq!(mi_bat.left, Some(70));
        assert_eq!(mi_bat.right, Some(75));
        assert_eq!(mi_bat.case, Some(40));
        assert!(mi_bat.case_charging);

        let sc_raw = [0x09, 0xFF, 0x00, 0x00, 0x01, 0x01, 0x01, 0x0E, 0x00, 4, 1, 0, 0, 0xAA];
        let (sc_bat, _) = parse_soundcore_state(&sc_raw);
        let sc_bat = sc_bat.expect("soundcore");
        assert_eq!(sc_bat.level, Some(80));
        assert!(sc_bat.is_charging);
    }
}
