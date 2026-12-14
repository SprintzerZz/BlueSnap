//! Sony MDR v1/v2 RFCOMM protocol for WH/WF-1000X, LinkBuds, ULT WEAR, WH-CH series.

use crate::core::rfcomm::RfcommPool;
use crate::core::vendors::VendorTelemetry;
use crate::models::{now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo};
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;
use std::time::Duration;

pub const SONY_MDR_V2_UUID: &str = "956c7b26-d49a-4ba8-b03f-b17d393cb6e2";
pub const SONY_MDR_V2_ALT_UUID: &str = "956c7b26-b496-4447-ad7b-3a47900d8c86";
pub const SONY_MDR_V1_UUID: &str = "96cc203e-5068-46ad-b32d-e316f5e069ba";
pub const SONY_UUIDS: &[&str] = &[SONY_MDR_V2_UUID, SONY_MDR_V2_ALT_UUID, SONY_MDR_V1_UUID];

const SONY_NAME_HINTS: &[&str] = &[
    "wh-1000", "wf-1000", "wh-ch", "wf-c", "linkbuds", "ult wear", "mdr-", "sony", "inzone",
];

const START_MARKER: u8 = 0x3E;
const END_MARKER: u8 = 0x3C;
const ESCAPE_BYTE: u8 = 0x3D;

const DATA_TYPE_MDR: u8 = 0x0C;
const DATA_TYPE_MDR_NO2: u8 = 0x0E;

const CMD_BATTERY_GET: u8 = 0x10;
const CMD_BATTERY_RET: u8 = 0x11;
const CMD_NCASM_GET: u8 = 0x66;
const CMD_NCASM_RET: u8 = 0x67;
const CMD_NCASM_SET: u8 = 0x68;
const CMD_NCASM_NTFY: u8 = 0x69;

const BAT_INQ_SINGLE: u8 = 0x00;
const BAT_INQ_LEFT_RIGHT: u8 = 0x01;
const BAT_INQ_CRADLE: u8 = 0x02;

pub fn escape_sony_bytes(raw: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(raw.len() + 4);
    for &b in raw {
        if b == END_MARKER || b == ESCAPE_BYTE || b == START_MARKER {
            out.push(ESCAPE_BYTE);
            out.push(b & 0xEF);
        } else {
            out.push(b);
        }
    }
    out
}

pub fn unescape_sony_bytes(raw: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(raw.len());
    let mut i = 0usize;
    while i < raw.len() {
        if raw[i] == ESCAPE_BYTE && i + 1 < raw.len() {
            out.push(raw[i + 1] | 0x10);
            i += 2;
        } else {
            out.push(raw[i]);
            i += 1;
        }
    }
    out
}

pub fn build_sony_frame(data_type: u8, seq: u8, payload: &[u8]) -> Vec<u8> {
    let mut inner = Vec::with_capacity(6 + payload.len() + 1);
    inner.push(data_type);
    inner.push(seq);
    inner.extend_from_slice(&(payload.len() as u32).to_be_bytes());
    inner.extend_from_slice(payload);
    let checksum: u8 = inner.iter().fold(0u8, |acc, &b| acc.wrapping_add(b));
    inner.push(checksum);
    let escaped = escape_sony_bytes(&inner);
    let mut out = Vec::with_capacity(escaped.len() + 2);
    out.push(START_MARKER);
    out.extend_from_slice(&escaped);
    out.push(END_MARKER);
    out
}

#[derive(Debug, Clone)]
pub struct SonyFrame {
    pub data_type: u8,
    pub seq: u8,
    pub payload: Vec<u8>,
}

pub fn parse_sony_stream(raw: &[u8]) -> Vec<SonyFrame> {
    let mut frames = Vec::new();
    let mut idx = 0usize;
    let n = raw.len();
    while idx < n {
        let Some(rel_start) = raw[idx..].iter().position(|&b| b == START_MARKER) else {
            break;
        };
        let start = idx + rel_start;
        let Some(rel_end) = raw[start + 1..].iter().position(|&b| b == END_MARKER) else {
            break;
        };
        let end = start + 1 + rel_end;
        let inner = unescape_sony_bytes(&raw[start + 1..end]);
        idx = end + 1;
        if inner.len() < 7 {
            continue;
        }
        let (body, chk) = (&inner[..inner.len() - 1], inner[inner.len() - 1]);
        let sum: u8 = body.iter().fold(0u8, |acc, &b| acc.wrapping_add(b));
        if sum != chk {
            continue;
        }
        let data_type = body[0];
        let seq = body[1];
        let plen = u32::from_be_bytes([body[2], body[3], body[4], body[5]]) as usize;
        if body.len() < 6 + plen {
            continue;
        }
        frames.push(SonyFrame {
            data_type,
            seq,
            payload: body[6..6 + plen].to_vec(),
        });
    }
    frames
}

pub fn parse_sony_battery_frames(frames: &[SonyFrame]) -> Option<BatteryInfo> {
    let mut single = None;
    let mut left = None;
    let mut right = None;
    let mut case = None;
    let (mut chg, mut l_chg, mut r_chg, mut c_chg) = (false, false, false, false);

    for f in frames {
        if f.data_type != DATA_TYPE_MDR && f.data_type != DATA_TYPE_MDR_NO2 {
            continue;
        }
        let p = &f.payload;
        if p.len() < 4 || p[0] != CMD_BATTERY_RET {
            continue;
        }
        match p[1] {
            BAT_INQ_SINGLE => {
                if p[2] <= 100 {
                    single = Some(p[2]);
                }
                chg = p[3] != 0;
            }
            BAT_INQ_LEFT_RIGHT if p.len() >= 6 => {
                if p[2] <= 100 {
                    left = Some(p[2]);
                }
                l_chg = p[3] != 0;
                if p[4] <= 100 {
                    right = Some(p[4]);
                }
                r_chg = p[5] != 0;
            }
            BAT_INQ_CRADLE => {
                if p[2] <= 100 {
                    case = Some(p[2]);
                }
                c_chg = p[3] != 0;
            }
            _ => {}
        }
    }

    if single.is_none() && left.is_none() && right.is_none() && case.is_none() {
        return None;
    }

    Some(BatteryInfo {
        level: single,
        left,
        right,
        case,
        is_charging: chg || l_chg || r_chg,
        left_charging: l_chg,
        right_charging: r_chg,
        case_charging: c_chg,
        source: BatterySource::VendorSpp,
        protocol_label: "Sony MDR".to_string(),
        model_hint: String::new(),
        updated_at: now_epoch_secs(),
    })
}

pub fn parse_sony_anc_frames(frames: &[SonyFrame]) -> AncMode {
    for f in frames {
        if f.data_type != DATA_TYPE_MDR && f.data_type != DATA_TYPE_MDR_NO2 {
            continue;
        }
        let p = &f.payload;
        if p.len() < 5 || (p[0] != CMD_NCASM_RET && p[0] != CMD_NCASM_NTFY) {
            continue;
        }
        if p[2] == 0x00 {
            return AncMode::Off;
        }
        if p[1] == 0x17 {
            return if p[3] == 0x00 {
                AncMode::Anc
            } else {
                AncMode::Transparency
            };
        }
        if p.len() >= 6 {
            return if p[5] > 0 {
                AncMode::Transparency
            } else {
                AncMode::Anc
            };
        }
        return AncMode::Anc;
    }
    AncMode::Unknown
}

pub fn build_sony_anc_payload(mode: AncMode, v2: bool) -> Vec<u8> {
    if v2 {
        match mode {
            AncMode::Anc => vec![CMD_NCASM_SET, 0x17, 0x01, 0x00, 0x00, 0x00],
            AncMode::Transparency => vec![CMD_NCASM_SET, 0x17, 0x01, 0x01, 0x00, 0x14],
            _ => vec![CMD_NCASM_SET, 0x17, 0x00, 0x00, 0x00, 0x00],
        }
    } else {
        match mode {
            AncMode::Anc => vec![CMD_NCASM_SET, 0x02, 0x01, 0x01, 0x02, 0x01, 0x00, 0x00],
            AncMode::Transparency => vec![CMD_NCASM_SET, 0x02, 0x01, 0x01, 0x00, 0x01, 0x00, 0x14],
            _ => vec![CMD_NCASM_SET, 0x02, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00],
        }
    }
}

pub struct SonyMdrProtocol {
    seq: Mutex<HashMap<String, u8>>,
}

impl SonyMdrProtocol {
    pub fn new() -> Self {
        Self {
            seq: Mutex::new(HashMap::new()),
        }
    }

    fn next_seq(&self, mac: &str) -> u8 {
        if let Ok(mut map) = self.seq.lock() {
            let s = *map.get(mac).unwrap_or(&0);
            map.insert(mac.to_string(), s ^ 1);
            return s;
        }
        0
    }

    pub fn matches(&self, device: &BluetoothDeviceInfo, rfcomm_uuids: &HashSet<String>) -> bool {
        if SONY_UUIDS.iter().any(|u| rfcomm_uuids.contains(*u)) {
            return true;
        }
        let low = device.name.to_ascii_lowercase();
        SONY_NAME_HINTS.iter().any(|h| low.contains(h))
    }

    pub async fn query_telemetry(
        &self,
        device: &BluetoothDeviceInfo,
        pool: &RfcommPool,
    ) -> Option<VendorTelemetry> {
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool.acquire(&device.address, SONY_UUIDS, &[]).await {
                Ok(sess) => {
                    let is_v2 = sess.matched_uuid() != SONY_MDR_V1_UUID;
                    let queries = [
                        [CMD_BATTERY_GET, BAT_INQ_SINGLE],
                        [CMD_BATTERY_GET, BAT_INQ_LEFT_RIGHT],
                        [CMD_BATTERY_GET, BAT_INQ_CRADLE],
                        [CMD_NCASM_GET, if is_v2 { 0x17 } else { 0x02 }],
                    ];
                    let res: Result<Vec<u8>, String> = async {
                        for q in queries {
                            let pkt =
                                build_sony_frame(DATA_TYPE_MDR, self.next_seq(&device.address), &q);
                            sess.send(&pkt).await?;
                            tokio::time::sleep(Duration::from_millis(60)).await;
                        }
                        Ok(sess.drain(1300, 300).await)
                    }
                    .await;
                    match res {
                        Ok(data) if !data.is_empty() => {
                            raw = data;
                            break;
                        }
                        _ => pool.drop_device(&device.address).await,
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

        let frames = parse_sony_stream(&raw);
        let battery = parse_sony_battery_frames(&frames);
        let anc = parse_sony_anc_frames(&frames);
        if battery.is_none() && anc == AncMode::Unknown {
            return None;
        }
        Some(VendorTelemetry {
            vendor_key: "sony".to_string(),
            vendor_label: "Sony MDR".to_string(),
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
        let mut last_err: Option<String> = None;
        for attempt in 0..2 {
            match pool.acquire(&device.address, SONY_UUIDS, &[]).await {
                Ok(sess) => {
                    let is_v2 = sess.matched_uuid() != SONY_MDR_V1_UUID;
                    let payload = build_sony_anc_payload(mode, is_v2);
                    let pkt =
                        build_sony_frame(DATA_TYPE_MDR, self.next_seq(&device.address), &payload);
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
            return (false, format!("Sony MDR 切换失败: {}", err));
        }
        let label = match mode {
            AncMode::Anc => "降噪模式",
            AncMode::Transparency => "环境声模式",
            AncMode::Off => "关闭降噪",
            _ => "未知",
        };
        (true, format!("Sony 已切换至{}", label))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_sony_mdr_framing_battery_and_anc() {
        let bat = build_sony_frame(DATA_TYPE_MDR, 0, &[CMD_BATTERY_RET, BAT_INQ_LEFT_RIGHT, 80, 0, 75, 1]);
        let anc = build_sony_frame(DATA_TYPE_MDR, 1, &[CMD_NCASM_RET, 0x17, 0x01, 0x01, 0x00, 0x14]);
        let mut stream = bat;
        stream.extend_from_slice(&anc);

        let frames = parse_sony_stream(&stream);
        assert_eq!(frames.len(), 2);
        let parsed_bat = parse_sony_battery_frames(&frames).expect("sony bat");
        assert_eq!(parsed_bat.left, Some(80));
        assert_eq!(parsed_bat.right, Some(75));
        assert!(parsed_bat.right_charging);
        assert_eq!(parse_sony_anc_frames(&frames), AncMode::Transparency);
    }
}
