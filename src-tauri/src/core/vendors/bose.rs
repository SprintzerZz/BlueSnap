//! Bose BMAP (Bose Management and Audio Protocol) over RFCOMM Channel 8 / 2 / UUID.

use crate::core::rfcomm::RfcommPool;
use crate::core::vendors::VendorTelemetry;
use crate::models::{now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo};
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;
use std::time::Duration;

pub const BOSE_BMAP_UUID: &str = "00000000-deca-fade-deca-deafdecacaff";
pub const BOSE_RFCOMM_CHANNELS: &[u32] = &[8, 2];
const BOSE_NAME_HINTS: &[&str] = &[
    "bose",
    "qc35",
    "qc45",
    "qc ultra",
    "quietcomfort",
    "nc700",
    "soundlink",
    "soundsport",
];

// BMAP Function Blocks
pub const BLK_PRODUCT_INFO: u8 = 0x00;
pub const BLK_SETTINGS: u8 = 0x01;
pub const BLK_STATUS: u8 = 0x02;
pub const BLK_AUDIO_MODES: u8 = 0x1F;

// BMAP Operators
pub const OP_GET: u8 = 0x01;
pub const OP_SETGET: u8 = 0x02;
pub const OP_STATUS: u8 = 0x03;
pub const OP_START: u8 = 0x05;
pub const OP_RESULT: u8 = 0x06;

// Key Function IDs
pub const FN_INIT: u8 = 0x01;
pub const FN_PRODUCT_ID: u8 = 0x03;
pub const FN_BATTERY: u8 = 0x02;
pub const FN_CNC: u8 = 0x05;
pub const FN_ANR_LEGACY: u8 = 0x06;
pub const FN_CURRENT_MODE: u8 = 0x03;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BoseDialect {
    Unknown,
    AudioModes,
    Cnc,
    Anr,
}

pub fn build_bmap_packet(block: u8, func: u8, op: u8, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(4 + payload.len());
    out.push(block);
    out.push(func);
    out.push(op);
    out.push(payload.len() as u8);
    out.extend_from_slice(payload);
    out
}

#[derive(Debug, Clone)]
pub struct BmapFrame {
    pub block: u8,
    pub func: u8,
    pub op: u8,
    pub payload: Vec<u8>,
}

pub fn parse_bmap_stream(raw: &[u8]) -> Vec<BmapFrame> {
    let mut frames = Vec::new();
    let mut idx = 0usize;
    let n = raw.len();
    while idx + 4 <= n {
        let block = raw[idx];
        let func = raw[idx + 1];
        let op = raw[idx + 2];
        let plen = raw[idx + 3] as usize;
        if op > 0x07 || idx + 4 + plen > n {
            idx += 1;
            continue;
        }
        frames.push(BmapFrame {
            block,
            func,
            op,
            payload: raw[idx + 4..idx + 4 + plen].to_vec(),
        });
        idx += 4 + plen;
    }
    frames
}

pub fn parse_bose_battery_payload(payload: &[u8]) -> Option<BatteryInfo> {
    if payload.is_empty() {
        return None;
    }

    if payload.len() >= 4 && payload.len() % 4 == 0 {
        let mut single = None;
        let mut left = None;
        let mut right = None;
        let mut case = None;
        for chunk in payload.chunks_exact(4) {
            let pct = chunk[0];
            let comp = chunk[3];
            if pct > 100 {
                continue;
            }
            match comp {
                1 => left = Some(pct),
                2 => right = Some(pct),
                3 => case = Some(pct),
                0 | 4 if single.is_none() => single = Some(pct),
                _ => {}
            }
        }
        if left.is_some() || right.is_some() || case.is_some() {
            return Some(BatteryInfo {
                left,
                right,
                case,
                source: BatterySource::VendorSpp,
                protocol_label: "Bose BMAP".to_string(),
                updated_at: now_epoch_secs(),
                ..Default::default()
            });
        }
        if let Some(s) = single {
            return Some(BatteryInfo {
                level: Some(s),
                source: BatterySource::VendorSpp,
                protocol_label: "Bose BMAP".to_string(),
                updated_at: now_epoch_secs(),
                ..Default::default()
            });
        }
    }

    let lvl = payload[0];
    if lvl <= 100 {
        return Some(BatteryInfo {
            level: Some(lvl),
            source: BatterySource::VendorSpp,
            protocol_label: "Bose BMAP".to_string(),
            updated_at: now_epoch_secs(),
            ..Default::default()
        });
    }
    None
}

pub fn parse_bose_telemetry(frames: &[BmapFrame]) -> (Option<BatteryInfo>, AncMode, BoseDialect) {
    let mut battery = None;
    let mut anc_audio_modes = AncMode::Unknown;
    let mut anc_cnc = AncMode::Unknown;
    let mut anc_anr = AncMode::Unknown;
    let mut has_audio_modes = false;
    let mut has_cnc = false;
    let mut has_anr = false;

    for f in frames {
        if f.op != OP_STATUS && f.op != OP_RESULT {
            continue;
        }
        if f.block == BLK_STATUS && f.func == FN_BATTERY {
            if let Some(parsed) = parse_bose_battery_payload(&f.payload) {
                battery = Some(parsed);
            }
        } else if f.block == BLK_AUDIO_MODES && f.func == FN_CURRENT_MODE && !f.payload.is_empty() {
            has_audio_modes = true;
            match f.payload[0] {
                0 => anc_audio_modes = AncMode::Anc,
                1 => anc_audio_modes = AncMode::Transparency,
                _ => {}
            }
        } else if f.block == BLK_SETTINGS && f.func == FN_CNC && f.payload.len() >= 2 {
            has_cnc = true;
            let (inv_level, enabled) = if f.payload.len() >= 3 {
                (f.payload[1], f.payload[2])
            } else {
                (f.payload[0], f.payload[1])
            };
            anc_cnc = if enabled == 0 {
                AncMode::Off
            } else if inv_level >= 8 {
                AncMode::Transparency
            } else {
                AncMode::Anc
            };
        } else if f.block == BLK_SETTINGS && f.func == FN_ANR_LEGACY && !f.payload.is_empty() {
            has_anr = true;
            anc_anr = match f.payload[0] {
                0x00 => AncMode::Off,
                0x01 => AncMode::Anc,
                0x02 | 0x03 => AncMode::AncLight,
                _ => AncMode::Unknown,
            };
        }
    }

    if has_audio_modes {
        (battery, anc_audio_modes, BoseDialect::AudioModes)
    } else if has_cnc {
        (battery, anc_cnc, BoseDialect::Cnc)
    } else if has_anr {
        (battery, anc_anr, BoseDialect::Anr)
    } else {
        (battery, AncMode::Unknown, BoseDialect::Unknown)
    }
}

pub struct BoseBmapProtocol {
    dialect_by_mac: Mutex<HashMap<String, BoseDialect>>,
}

impl BoseBmapProtocol {
    pub fn new() -> Self {
        Self {
            dialect_by_mac: Mutex::new(HashMap::new()),
        }
    }

    pub fn supported_modes_for(&self, device: &BluetoothDeviceInfo) -> Vec<AncMode> {
        let dialect = self
            .dialect_by_mac
            .lock()
            .ok()
            .and_then(|m| m.get(&device.address).copied())
            .unwrap_or(BoseDialect::Unknown);
        match dialect {
            BoseDialect::AudioModes => vec![AncMode::Anc, AncMode::Transparency],
            BoseDialect::Anr => vec![AncMode::Anc, AncMode::AncLight, AncMode::Off],
            _ => vec![AncMode::Anc, AncMode::Transparency, AncMode::Off],
        }
    }

    pub fn matches(&self, device: &BluetoothDeviceInfo, rfcomm_uuids: &HashSet<String>) -> bool {
        if rfcomm_uuids.contains(BOSE_BMAP_UUID) {
            return true;
        }
        let low = device.name.to_ascii_lowercase();
        BOSE_NAME_HINTS.iter().any(|h| low.contains(h))
    }

    pub async fn query_telemetry(
        &self,
        device: &BluetoothDeviceInfo,
        pool: &RfcommPool,
    ) -> Option<VendorTelemetry> {
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool
                .acquire(&device.address, &[BOSE_BMAP_UUID], BOSE_RFCOMM_CHANNELS)
                .await
            {
                Ok(sess) => {
                    let res: Result<Vec<u8>, String> = async {
                        sess.send(&build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET, &[]))
                            .await?;
                        tokio::time::sleep(Duration::from_millis(60)).await;
                        sess.send(&build_bmap_packet(BLK_PRODUCT_INFO, FN_PRODUCT_ID, OP_GET, &[]))
                            .await?;
                        sess.send(&build_bmap_packet(BLK_STATUS, FN_BATTERY, OP_GET, &[]))
                            .await?;
                        sess.send(&build_bmap_packet(
                            BLK_AUDIO_MODES,
                            FN_CURRENT_MODE,
                            OP_GET,
                            &[],
                        ))
                        .await?;
                        sess.send(&build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET, &[]))
                            .await?;
                        sess.send(&build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_GET, &[]))
                            .await?;
                        Ok(sess.drain(1100, 250).await)
                    }
                    .await;
                    match res {
                        Ok(data) if !data.is_empty() => {
                            raw = data;
                            break;
                        }
                        _ => {
                            pool.drop_device(&device.address).await;
                        }
                    }
                }
                Err(_) => {
                    pool.drop_device(&device.address).await;
                    if attempt == 0 {
                        tokio::time::sleep(Duration::from_millis(350)).await;
                        continue;
                    }
                    return None;
                }
            }
        }

        let frames = parse_bmap_stream(&raw);
        let (battery, anc, dialect) = parse_bose_telemetry(&frames);
        if dialect != BoseDialect::Unknown {
            if let Ok(mut map) = self.dialect_by_mac.lock() {
                map.insert(device.address.clone(), dialect);
            }
        }
        if battery.is_none() && anc == AncMode::Unknown {
            return None;
        }
        Some(VendorTelemetry {
            vendor_key: "bose".to_string(),
            vendor_label: "Bose BMAP".to_string(),
            battery,
            anc_mode: anc,
            supports_anc: true,
            supported_anc_modes: self.supported_modes_for(device),
            model_hint: String::new(),
        })
    }

    pub async fn set_anc_mode(
        &self,
        device: &BluetoothDeviceInfo,
        mode: AncMode,
        pool: &RfcommPool,
    ) -> (bool, String) {
        let mut dialect = self
            .dialect_by_mac
            .lock()
            .ok()
            .and_then(|m| m.get(&device.address).copied())
            .unwrap_or(BoseDialect::Unknown);

        if dialect == BoseDialect::AudioModes && mode == AncMode::Off {
            return (
                false,
                "该 Bose 型号仅支持消噪（Quiet）与通透（Aware）模式".to_string(),
            );
        }

        let mut last_err: Option<String> = None;
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool
                .acquire(&device.address, &[BOSE_BMAP_UUID], BOSE_RFCOMM_CHANNELS)
                .await
            {
                Ok(sess) => {
                    let res: Result<Vec<u8>, String> = async {
                        let _ = sess.drain(80, 50).await;
                        if dialect == BoseDialect::Unknown {
                            sess.send(&build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET, &[]))
                                .await?;
                            sess.send(&build_bmap_packet(
                                BLK_AUDIO_MODES,
                                FN_CURRENT_MODE,
                                OP_GET,
                                &[],
                            ))
                            .await?;
                            sess.send(&build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET, &[]))
                                .await?;
                            sess.send(&build_bmap_packet(
                                BLK_SETTINGS,
                                FN_ANR_LEGACY,
                                OP_GET,
                                &[],
                            ))
                            .await?;
                            let probe_raw = sess.drain(600, 200).await;
                            let (_, _, detected) = parse_bose_telemetry(&parse_bmap_stream(&probe_raw));
                            if detected != BoseDialect::Unknown {
                                dialect = detected;
                                if let Ok(mut map) = self.dialect_by_mac.lock() {
                                    map.insert(device.address.clone(), detected);
                                }
                            }
                        }

                        match dialect {
                            BoseDialect::AudioModes => {
                                let mode_idx = if mode == AncMode::Anc { 0x00 } else { 0x01 };
                                sess.send(&build_bmap_packet(
                                    BLK_AUDIO_MODES,
                                    FN_CURRENT_MODE,
                                    OP_START,
                                    &[mode_idx, 0x01],
                                ))
                                .await?;
                                tokio::time::sleep(Duration::from_millis(220)).await;
                                sess.send(&build_bmap_packet(
                                    BLK_AUDIO_MODES,
                                    FN_CURRENT_MODE,
                                    OP_GET,
                                    &[],
                                ))
                                .await?;
                            }
                            BoseDialect::Cnc => {
                                let payload: [u8; 2] = match mode {
                                    AncMode::Anc => [0x00, 0x01],
                                    AncMode::Transparency => [0x0A, 0x01],
                                    _ => [0x00, 0x00],
                                };
                                sess.send(&build_bmap_packet(
                                    BLK_SETTINGS,
                                    FN_CNC,
                                    OP_SETGET,
                                    &payload,
                                ))
                                .await?;
                                tokio::time::sleep(Duration::from_millis(180)).await;
                                sess.send(&build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET, &[]))
                                    .await?;
                            }
                            _ => {
                                let val = match mode {
                                    AncMode::Anc => 0x01,
                                    AncMode::AncLight | AncMode::Transparency => 0x03,
                                    _ => 0x00,
                                };
                                sess.send(&build_bmap_packet(
                                    BLK_SETTINGS,
                                    FN_ANR_LEGACY,
                                    OP_SETGET,
                                    &[val],
                                ))
                                .await?;
                                tokio::time::sleep(Duration::from_millis(180)).await;
                                sess.send(&build_bmap_packet(
                                    BLK_SETTINGS,
                                    FN_ANR_LEGACY,
                                    OP_GET,
                                    &[],
                                ))
                                .await?;
                            }
                        }
                        Ok(sess.drain(750, 220).await)
                    }
                    .await;
                    match res {
                        Ok(data) => {
                            raw = data;
                            last_err = None;
                            break;
                        }
                        Err(e) => {
                            pool.drop_device(&device.address).await;
                            last_err = Some(e);
                            if attempt == 0 {
                                tokio::time::sleep(Duration::from_millis(400)).await;
                            }
                        }
                    }
                }
                Err(e) => {
                    pool.drop_device(&device.address).await;
                    last_err = Some(e);
                    if attempt == 0 {
                        tokio::time::sleep(Duration::from_millis(400)).await;
                    }
                }
            }
        }

        if let Some(err) = last_err {
            return (false, format!("Bose BMAP 切换失败: {}", err));
        }

        let (_, actual, _) = parse_bose_telemetry(&parse_bmap_stream(&raw));
        let label = match mode {
            AncMode::Anc => "消噪模式 (Quiet)",
            AncMode::AncLight => "低降噪模式",
            AncMode::Transparency => "通透模式 (Aware)",
            AncMode::Off => "关闭降噪",
            AncMode::Unknown => "未知",
        };
        if actual == mode || actual == AncMode::Unknown {
            (true, format!("Bose 已切换至{}", label))
        } else {
            (false, "Bose 未响应模式切换".to_string())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_bose_bmap_battery_and_anc() {
        let mut raw = build_bmap_packet(
            BLK_STATUS,
            FN_BATTERY,
            OP_STATUS,
            &[100, 0, 0, 1, 90, 0, 0, 2],
        );
        raw.extend_from_slice(&build_bmap_packet(
            BLK_AUDIO_MODES,
            FN_CURRENT_MODE,
            OP_STATUS,
            &[0x01],
        ));
        let frames = parse_bmap_stream(&raw);
        let (bat, anc, dialect) = parse_bose_telemetry(&frames);
        let bat = bat.expect("bose battery");
        assert_eq!(bat.left, Some(100));
        assert_eq!(bat.right, Some(90));
        assert_eq!(anc, AncMode::Transparency);
        assert_eq!(dialect, BoseDialect::AudioModes);
    }
}
