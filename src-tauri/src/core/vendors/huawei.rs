//! Huawei & Honor FreeBuds RFCOMM SPP protocol (0x5A + CRC16/XMODEM).

use crate::core::rfcomm::RfcommPool;
use crate::core::vendors::VendorTelemetry;
use crate::models::{now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo};
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;
use std::time::Duration;

pub const SPP_UUID: &str = "00001101-0000-1000-8000-00805f9b34fb";
pub const HUAWEI_CUSTOM_UUID: &str = "0000fd9a-0000-1000-8000-00805f9b34fb";

pub const CMD_BATTERY_GET: [u8; 2] = [0x01, 0x08];
pub const CMD_BATTERY_NOTIFY: [u8; 2] = [0x01, 0x27];
pub const CMD_ANC_GET: [u8; 2] = [0x2B, 0x2A];
pub const CMD_ANC_SET: [u8; 2] = [0x2B, 0x04];
pub const CMD_ANC_NOTIFY: [u8; 2] = [0x2B, 0x03];

const HUAWEI_NAME_HINTS: &[&str] = &[
    "freebuds",
    "freelace",
    "huawei",
    "honor earbuds",
    "honor choice",
    "flypods",
    "freeclip",
];

pub fn crc16_xmodem(data: &[u8]) -> u16 {
    let mut crc: u16 = 0;
    for &byte in data {
        crc ^= (byte as u16) << 8;
        for _ in 0..8 {
            if (crc & 0x8000) != 0 {
                crc = (crc << 1) ^ 0x1021;
            } else {
                crc <<= 1;
            }
        }
    }
    crc
}

pub fn build_huawei_packet(cmd: [u8; 2], tlvs: &[(u8, &[u8])]) -> Vec<u8> {
    let mut body = Vec::with_capacity(16);
    body.push(0x00);
    body.extend_from_slice(&cmd);
    for &(tag, val) in tlvs {
        body.push(tag);
        body.push(val.len() as u8);
        body.extend_from_slice(val);
    }
    let mut header = Vec::with_capacity(3 + body.len() + 2);
    header.push(0x5A);
    header.extend_from_slice(&(body.len() as u16).to_be_bytes());
    header.extend_from_slice(&body);
    let crc = crc16_xmodem(&header);
    header.extend_from_slice(&crc.to_be_bytes());
    header
}

#[derive(Debug, Clone)]
pub struct HuaweiFrame {
    pub cmd: [u8; 2],
    pub tlvs: HashMap<u8, Vec<u8>>,
}

pub fn parse_huawei_stream(raw: &[u8]) -> Vec<HuaweiFrame> {
    let mut frames = Vec::new();
    let mut idx = 0usize;
    let n = raw.len();
    while idx + 8 <= n {
        if raw[idx] != 0x5A {
            idx += 1;
            continue;
        }
        let length = u16::from_be_bytes([raw[idx + 1], raw[idx + 2]]) as usize;
        let total_len = 3 + length + 2;
        if length < 3 || idx + total_len > n {
            idx += 1;
            continue;
        }
        let frame_wo_crc = &raw[idx..idx + 3 + length];
        let expected_crc = u16::from_be_bytes([raw[idx + 3 + length], raw[idx + 4 + length]]);
        if crc16_xmodem(frame_wo_crc) != expected_crc {
            idx += 1;
            continue;
        }

        let body = &raw[idx + 3..idx + 3 + length];
        let cmd = [body[1], body[2]];
        let mut tlvs = HashMap::new();
        let mut pos = 3usize;
        while pos + 2 <= body.len() {
            let tag = body[pos];
            let vlen = body[pos + 1] as usize;
            pos += 2;
            if pos + vlen > body.len() {
                break;
            }
            tlvs.insert(tag, body[pos..pos + vlen].to_vec());
            pos += vlen;
        }
        frames.push(HuaweiFrame { cmd, tlvs });
        idx += total_len;
    }
    frames
}

pub fn parse_huawei_battery(tlvs: &HashMap<u8, Vec<u8>>) -> Option<BatteryInfo> {
    let global_lvl = tlvs
        .get(&1)
        .and_then(|v| v.first().copied())
        .filter(|&v| v <= 100);

    let (left, right, case) = if let Some(v) = tlvs.get(&2).filter(|v| v.len() >= 3) {
        (
            (v[0] <= 100).then_some(v[0]),
            (v[1] <= 100).then_some(v[1]),
            (v[2] <= 100).then_some(v[2]),
        )
    } else {
        (None, None, None)
    };

    let (l_chg, r_chg, c_chg) = if let Some(v) = tlvs.get(&3).filter(|v| v.len() >= 3) {
        (v[0] != 0, v[1] != 0, v[2] != 0)
    } else {
        (false, false, false)
    };

    if global_lvl.is_none() && left.is_none() && right.is_none() && case.is_none() {
        return None;
    }

    Some(BatteryInfo {
        level: global_lvl,
        left,
        right,
        case,
        is_charging: l_chg || r_chg,
        left_charging: l_chg,
        right_charging: r_chg,
        case_charging: c_chg,
        source: BatterySource::VendorSpp,
        protocol_label: "Huawei SPP".to_string(),
        model_hint: String::new(),
        updated_at: now_epoch_secs(),
    })
}

pub fn is_open_fit_huawei(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    if ["pro", "4i", "5i", "6i", "se", "studio", "freelace"]
        .iter()
        .any(|k| low.contains(k))
    {
        return false;
    }
    ["freebuds 3", "freebuds 4", "freebuds 5"]
        .iter()
        .any(|k| low.contains(k))
}

pub fn parse_huawei_anc(tlvs: &HashMap<u8, Vec<u8>>, open_fit: bool) -> AncMode {
    let Some(raw) = tlvs.get(&1).filter(|v| v.len() >= 2) else {
        return AncMode::Unknown;
    };
    let (level_byte, mode_byte) = (raw[0], raw[1]);
    match mode_byte {
        0 => AncMode::Off,
        1 => {
            if open_fit && level_byte == 1 {
                AncMode::AncLight
            } else {
                AncMode::Anc
            }
        }
        2 => {
            if open_fit {
                AncMode::Off
            } else {
                AncMode::Transparency
            }
        }
        _ => AncMode::Unknown,
    }
}

pub fn build_huawei_anc_set(mode: AncMode) -> Vec<u8> {
    let payload: [u8; 2] = match mode {
        AncMode::Anc => [0x01, 0x02],
        AncMode::AncLight => [0x01, 0x01],
        AncMode::Transparency => [0x02, 0xFF],
        _ => [0x00, 0x00],
    };
    build_huawei_packet(CMD_ANC_SET, &[(1, &payload)])
}

pub struct HuaweiFreeBudsProtocol {
    last_mode: Mutex<HashMap<String, AncMode>>,
}

impl HuaweiFreeBudsProtocol {
    pub fn new() -> Self {
        Self {
            last_mode: Mutex::new(HashMap::new()),
        }
    }

    pub fn supported_modes_for(&self, device: &BluetoothDeviceInfo) -> Vec<AncMode> {
        if is_open_fit_huawei(&device.name) {
            vec![AncMode::Anc, AncMode::AncLight, AncMode::Off]
        } else {
            vec![AncMode::Anc, AncMode::Transparency, AncMode::Off]
        }
    }

    pub fn matches(&self, device: &BluetoothDeviceInfo, rfcomm_uuids: &HashSet<String>) -> bool {
        let low = device.name.to_ascii_lowercase();
        if HUAWEI_NAME_HINTS.iter().any(|h| low.contains(h)) {
            return rfcomm_uuids.contains(SPP_UUID) || rfcomm_uuids.is_empty();
        }
        rfcomm_uuids.contains(HUAWEI_CUSTOM_UUID) && rfcomm_uuids.contains(SPP_UUID)
    }

    pub async fn query_telemetry(
        &self,
        device: &BluetoothDeviceInfo,
        pool: &RfcommPool,
    ) -> Option<VendorTelemetry> {
        let open_fit = is_open_fit_huawei(&device.name);
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool.acquire(&device.address, &[SPP_UUID], &[]).await {
                Ok(sess) => {
                    let pkt_bat = build_huawei_packet(CMD_BATTERY_GET, &[(1, &[]), (2, &[]), (3, &[])]);
                    let pkt_anc = build_huawei_packet(CMD_ANC_GET, &[(1, &[])]);
                    let res = async {
                        sess.send(&pkt_bat).await?;
                        tokio::time::sleep(Duration::from_millis(80)).await;
                        sess.send(&pkt_anc).await?;
                        Ok::<Vec<u8>, String>(sess.drain(1100, 300).await)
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

        let frames = parse_huawei_stream(&raw);
        let mut battery = None;
        let mut anc = AncMode::Unknown;
        for f in &frames {
            if f.cmd == CMD_BATTERY_GET || f.cmd == CMD_BATTERY_NOTIFY {
                if let Some(parsed) = parse_huawei_battery(&f.tlvs) {
                    battery = Some(parsed);
                }
            } else if f.cmd == CMD_ANC_GET || f.cmd == CMD_ANC_NOTIFY {
                let parsed_anc = parse_huawei_anc(&f.tlvs, open_fit);
                if parsed_anc != AncMode::Unknown {
                    anc = parsed_anc;
                }
            }
        }

        if battery.is_none() && anc == AncMode::Unknown {
            return None;
        }
        if anc != AncMode::Unknown {
            if let Ok(mut map) = self.last_mode.lock() {
                map.insert(device.address.clone(), anc);
            }
        }

        Some(VendorTelemetry {
            vendor_key: "huawei".to_string(),
            vendor_label: "Huawei SPP".to_string(),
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
        let open_fit = is_open_fit_huawei(&device.name);
        if open_fit && mode == AncMode::Transparency {
            return (false, "半入耳式耳机硬件不支持通透模式".to_string());
        }

        let prev_hw_mode = self
            .last_mode
            .lock()
            .ok()
            .and_then(|m| m.get(&device.address).copied())
            .unwrap_or(AncMode::Unknown);

        let mut last_err: Option<String> = None;
        let mut raw = Vec::new();
        for attempt in 0..2 {
            match pool.acquire(&device.address, &[SPP_UUID], &[]).await {
                Ok(sess) => {
                    let res: Result<Vec<u8>, String> = async {
                        let _ = sess.drain(120, 60).await;
                        if matches!(mode, AncMode::Anc | AncMode::AncLight)
                            && !matches!(prev_hw_mode, AncMode::Anc | AncMode::AncLight)
                        {
                            let wake = build_huawei_packet(CMD_ANC_SET, &[(1, &[0x01, 0xFF])]);
                            sess.send(&wake).await?;
                            tokio::time::sleep(Duration::from_millis(140)).await;
                        }
                        sess.send(&build_huawei_anc_set(mode)).await?;
                        tokio::time::sleep(Duration::from_millis(180)).await;
                        sess.send(&build_huawei_packet(CMD_ANC_GET, &[(1, &[])])).await?;
                        Ok(sess.drain(850, 250).await)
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
            return (false, format!("华为协议切换失败: {}", err));
        }

        let frames = parse_huawei_stream(&raw);
        let ack_ok = frames.iter().any(|f| f.cmd == CMD_ANC_SET);
        let mut actual = AncMode::Unknown;
        for f in &frames {
            if f.cmd == CMD_ANC_GET || f.cmd == CMD_ANC_NOTIFY {
                let val = parse_huawei_anc(&f.tlvs, open_fit);
                if val != AncMode::Unknown {
                    actual = val;
                }
            }
        }

        let label = match mode {
            AncMode::Anc => {
                if open_fit {
                    "均衡降噪"
                } else {
                    "降噪模式"
                }
            }
            AncMode::AncLight => "轻度降噪",
            AncMode::Transparency => "通透模式",
            AncMode::Off => "关闭降噪",
            AncMode::Unknown => "未知",
        };

        if actual != AncMode::Unknown {
            if let Ok(mut map) = self.last_mode.lock() {
                map.insert(device.address.clone(), actual);
            }
        }
        if actual == mode || (ack_ok && actual == AncMode::Unknown) {
            if let Ok(mut map) = self.last_mode.lock() {
                map.insert(device.address.clone(), mode);
            }
            return (true, format!("已切换至{}", label));
        }
        if actual != AncMode::Unknown {
            return (false, "耳机未切换（请确认双耳已正确佩戴）".to_string());
        }
        (true, format!("已发送{}指令", label))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_huawei_real_freebuds5_capture() {
        let bat_pkt = build_huawei_packet(
            CMD_BATTERY_GET,
            &[(1, &[95]), (2, &[95, 90, 75]), (3, &[0, 0, 1])],
        );
        let anc_pkt = build_huawei_packet(CMD_ANC_GET, &[(1, &[0x01, 0x01])]);
        let mut stream = bat_pkt;
        stream.extend_from_slice(&anc_pkt);

        let frames = parse_huawei_stream(&stream);
        assert_eq!(frames.len(), 2);
        let bat = parse_huawei_battery(&frames[0].tlvs).expect("huawei bat");
        assert_eq!(bat.left, Some(95));
        assert_eq!(bat.right, Some(90));
        assert_eq!(bat.case, Some(75));
        assert!(bat.case_charging);

        assert!(is_open_fit_huawei("HUAWEI FreeBuds 5"));
        assert!(!is_open_fit_huawei("HUAWEI FreeBuds Pro 3"));
        assert_eq!(parse_huawei_anc(&frames[1].tlvs, true), AncMode::AncLight);
        assert_eq!(parse_huawei_anc(&frames[1].tlvs, false), AncMode::Anc);
    }
}
