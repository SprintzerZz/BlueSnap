//! Samsung Galaxy Buds RFCOMM SPP protocol (0xFD..0xDD / 0xFE..0xDC + CRC16).

use crate::core::rfcomm::RfcommPool;
use crate::core::vendors::VendorTelemetry;
use crate::models::{now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo};
use std::collections::HashSet;
use std::time::Duration;

pub const GALAXY_BUDS_UUIDS: &[&str] = &[
    "2e73a4ad-332d-41fc-90e2-16bef06523f2",
    "a23d00bc-217c-123b-9c00-fc44577136ee",
    "00001102-0000-1000-8000-00805f9b34fd",
    "00001101-0000-1000-8000-00805f9b34fb",
];
const GALAXY_NAME_HINTS: &[&str] = &[
    "galaxy buds",
    "buds+",
    "buds live",
    "buds pro",
    "buds2",
    "buds3",
    "buds fe",
];

const SOF_MODERN: u8 = 0xFD;
const EOF_MODERN: u8 = 0xDD;
const SOF_LEGACY: u8 = 0xFE;
const EOF_LEGACY: u8 = 0xDC;

pub const MSG_STATUS_UPDATED: u8 = 0x60;
pub const MSG_EXTENDED_STATUS_UPDATED: u8 = 0x61;
pub const MSG_SET_NOISE_CONTROLS: u8 = 0x78;

pub fn crc16_ccitt_samsung(data: &[u8]) -> u16 {
    let mut crc: u16 = 0;
    for &b in data {
        crc ^= (b as u16) << 8;
        for _ in 0..8 {
            crc = if (crc & 0x8000) != 0 {
                (crc << 1) ^ 0x1021
            } else {
                crc << 1
            };
        }
    }
    crc
}

pub fn build_galaxy_buds_packet(msg_id: u8, payload: &[u8], legacy: bool) -> Vec<u8> {
    let mut body = Vec::with_capacity(1 + payload.len());
    body.push(msg_id);
    body.extend_from_slice(payload);
    let crc = crc16_ccitt_samsung(&body).to_le_bytes();
    let frame_size = (body.len() + 2) as u16;
    let header = (frame_size & 0x03FF).to_le_bytes();
    let (sof, eof) = if legacy {
        (SOF_LEGACY, EOF_LEGACY)
    } else {
        (SOF_MODERN, EOF_MODERN)
    };
    let mut out = Vec::with_capacity(4 + body.len() + 2);
    out.push(sof);
    out.extend_from_slice(&header);
    out.extend_from_slice(&body);
    out.extend_from_slice(&crc);
    out.push(eof);
    out
}

#[derive(Debug, Clone)]
pub struct GalaxyBudsFrame {
    pub msg_id: u8,
    pub payload: Vec<u8>,
}

pub fn parse_galaxy_buds_stream(raw: &[u8]) -> Vec<GalaxyBudsFrame> {
    let mut frames = Vec::new();
    let mut idx = 0usize;
    let n = raw.len();
    while idx + 6 <= n {
        let sof = raw[idx];
        if sof != SOF_MODERN && sof != SOF_LEGACY {
            idx += 1;
            continue;
        }
        let expected_eof = if sof == SOF_LEGACY {
            EOF_LEGACY
        } else {
            EOF_MODERN
        };
        let header = u16::from_le_bytes([raw[idx + 1], raw[idx + 2]]);
        let size = (header & 0x03FF) as usize;
        let total_len = 1 + 2 + size + 1;
        if size < 3 || idx + total_len > n || raw[idx + total_len - 1] != expected_eof {
            idx += 1;
            continue;
        }
        let body_with_crc = &raw[idx + 3..idx + 3 + size];
        let body = &body_with_crc[..size - 2];
        let crc_le = u16::from_le_bytes([body_with_crc[size - 2], body_with_crc[size - 1]]);
        let crc_be = u16::from_be_bytes([body_with_crc[size - 2], body_with_crc[size - 1]]);
        let calc = crc16_ccitt_samsung(body);
        if calc != crc_le && calc != crc_be {
            idx += 1;
            continue;
        }
        frames.push(GalaxyBudsFrame {
            msg_id: body[0],
            payload: body[1..].to_vec(),
        });
        idx += total_len;
    }
    frames
}

pub fn parse_galaxy_buds_status(frames: &[GalaxyBudsFrame]) -> (Option<BatteryInfo>, AncMode) {
    let mut battery = None;
    let mut anc = AncMode::Unknown;

    for f in frames {
        let p = &f.payload;
        if f.msg_id == MSG_EXTENDED_STATUS_UPDATED && p.len() >= 8 {
            let left = (p[2] <= 100).then_some(p[2]);
            let right = (p[3] <= 100).then_some(p[3]);
            let case = (p[7] <= 100).then_some(p[7]);
            if left.is_some() || right.is_some() || case.is_some() {
                battery = Some(BatteryInfo {
                    left,
                    right,
                    case,
                    source: BatterySource::VendorSpp,
                    protocol_label: "Galaxy Buds".to_string(),
                    updated_at: now_epoch_secs(),
                    ..Default::default()
                });
            }
            if p.len() >= 9 && p[8] == 1 {
                anc = AncMode::Transparency;
            }
            if p.len() >= 25 {
                anc = match p[24] {
                    0 => AncMode::Off,
                    1 => AncMode::Anc,
                    2 => AncMode::Transparency,
                    _ => anc,
                };
            }
        } else if f.msg_id == MSG_STATUS_UPDATED && p.len() >= 6 {
            let left = (p[1] <= 100).then_some(p[1]);
            let right = (p[2] <= 100).then_some(p[2]);
            let case = (p.len() >= 7 && p[6] <= 100).then_some(p[6]);
            if left.is_some() || right.is_some() || case.is_some() {
                battery = Some(BatteryInfo {
                    left,
                    right,
                    case,
                    source: BatterySource::VendorSpp,
                    protocol_label: "Galaxy Buds".to_string(),
                    updated_at: now_epoch_secs(),
                    ..Default::default()
                });
            }
        }
    }
    (battery, anc)
}

pub struct SamsungGalaxyBudsProtocol;

impl SamsungGalaxyBudsProtocol {
    pub fn matches(&self, device: &BluetoothDeviceInfo, rfcomm_uuids: &HashSet<String>) -> bool {
        if GALAXY_BUDS_UUIDS[..3].iter().any(|u| rfcomm_uuids.contains(*u)) {
            return true;
        }
        let low = device.name.to_ascii_lowercase();
        GALAXY_NAME_HINTS.iter().any(|h| low.contains(h))
    }

    pub async fn query_telemetry(
        &self,
        device: &BluetoothDeviceInfo,
        pool: &RfcommPool,
    ) -> Option<VendorTelemetry> {
        let mut frames = Vec::new();
        for attempt in 0..2 {
            match pool.acquire(&device.address, GALAXY_BUDS_UUIDS, &[]).await {
                Ok(sess) => {
                    let raw = sess.drain(1400, 400).await;
                    frames = parse_galaxy_buds_stream(&raw);
                    for f in &frames {
                        if f.msg_id == MSG_STATUS_UPDATED || f.msg_id == MSG_EXTENDED_STATUS_UPDATED {
                            let _ = sess
                                .send(&build_galaxy_buds_packet(f.msg_id, &[0x00], false))
                                .await;
                            break;
                        }
                    }
                    if !frames.is_empty() {
                        break;
                    }
                    pool.drop_device(&device.address).await;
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
        let (battery, anc) = parse_galaxy_buds_status(&frames);
        if battery.is_none() && anc == AncMode::Unknown {
            return None;
        }
        Some(VendorTelemetry {
            vendor_key: "samsung".to_string(),
            vendor_label: "Galaxy Buds".to_string(),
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
        let mode_byte = match mode {
            AncMode::Anc => 0x01,
            AncMode::Transparency => 0x02,
            _ => 0x00,
        };
        let mut last_err: Option<String> = None;
        for attempt in 0..2 {
            match pool.acquire(&device.address, GALAXY_BUDS_UUIDS, &[]).await {
                Ok(sess) => {
                    let pkt = build_galaxy_buds_packet(MSG_SET_NOISE_CONTROLS, &[mode_byte], false);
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
            return (false, format!("Galaxy Buds 切换失败: {}", err));
        }
        let label = match mode {
            AncMode::Anc => "主动降噪",
            AncMode::Transparency => "环境音模式",
            AncMode::Off => "关闭降噪",
            _ => "未知",
        };
        (true, format!("Galaxy Buds 已切换至{}", label))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_samsung_galaxy_buds_protocol() {
        let mut payload = vec![0u8; 25];
        payload[2] = 88;
        payload[3] = 82;
        payload[7] = 65;
        payload[24] = 1; // ANC
        let pkt = build_galaxy_buds_packet(MSG_EXTENDED_STATUS_UPDATED, &payload, false);
        let frames = parse_galaxy_buds_stream(&pkt);
        assert_eq!(frames.len(), 1);
        let (bat, anc) = parse_galaxy_buds_status(&frames);
        let bat = bat.expect("buds bat");
        assert_eq!(bat.left, Some(88));
        assert_eq!(bat.right, Some(82));
        assert_eq!(bat.case, Some(65));
        assert_eq!(anc, AncMode::Anc);
    }
}
