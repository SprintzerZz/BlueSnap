//! Native Win32 2.4GHz USB HID wireless peripheral discovery & battery monitor.
//!
//! Supports:
//! 1. Logitech HID++ 2.0 receivers & direct USB/wireless mice/keyboards
//!    (Lightspeed, Unifying, Logi Bolt — `VID 0x046D`, `UsagePage 0xFF00`):
//!    - `UnifiedBattery (0x1004)` (modern Bolt / Lightspeed)
//!    - `BatteryStatus (0x1000)` (G304 / G305 / classic Unifying & Lightspeed)
//!    - `BatteryVoltage (0x1001)` (older GPW / G903 / G502 Lightspeed with Li-ion curve)
//!    - `DeviceName (0x0005)` name & hardware device-type lookup
//! 2. Standard USB HID Battery Feature Reports (`UsagePage 0x06 / 0x20` or `0x85 / 0x66`)
//!    for any standards-compliant 2.4GHz peripheral.

use crate::models::{
    infer_category, now_epoch_secs, AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo,
    ConnectionState, DeviceCategory, DeviceProtocol,
};
use once_cell::sync::Lazy;
use std::collections::{HashMap, HashSet};
use std::ffi::c_void;
use std::sync::Mutex;
use std::time::{Duration, Instant};
use windows::core::PCWSTR;
use windows::Win32::Devices::DeviceAndDriverInstallation::{
    SetupDiDestroyDeviceInfoList, SetupDiEnumDeviceInterfaces, SetupDiGetClassDevsW,
    SetupDiGetDeviceInterfaceDetailW, DIGCF_DEVICEINTERFACE, DIGCF_PRESENT,
    SP_DEVICE_INTERFACE_DATA, SP_DEVICE_INTERFACE_DETAIL_DATA_W,
};
use windows::Win32::Devices::HumanInterfaceDevice::{
    HidD_FreePreparsedData, HidD_GetAttributes, HidD_GetFeature, HidD_GetHidGuid,
    HidD_GetPreparsedData, HidD_GetProductString, HidP_Feature, HidP_GetCaps, HidP_GetUsageValue,
    HidP_GetValueCaps, HIDD_ATTRIBUTES, HIDP_CAPS, HIDP_STATUS_SUCCESS, HIDP_VALUE_CAPS,
    PHIDP_PREPARSED_DATA,
};
use windows::Win32::Foundation::{
    CloseHandle, GetLastError, ERROR_IO_PENDING, GENERIC_READ, GENERIC_WRITE, HANDLE,
    INVALID_HANDLE_VALUE, WAIT_OBJECT_0,
};
use windows::Win32::Storage::FileSystem::{
    CreateFileW, ReadFile, WriteFile, FILE_ATTRIBUTE_NORMAL, FILE_FLAG_OVERLAPPED, FILE_SHARE_READ,
    FILE_SHARE_WRITE, OPEN_EXISTING,
};
use windows::Win32::System::IO::{CancelIo, GetOverlappedResult, OVERLAPPED};
use windows::Win32::System::Threading::{CreateEventW, ResetEvent, WaitForSingleObject};

const LOGITECH_VID: u16 = 0x046D;
const HIDPP_LONG_REPORT_ID: u8 = 0x11;
const HIDPP_SHORT_REPORT_ID: u8 = 0x10;
const HIDPP_LONG_LEN: usize = 20;
const HIDPP_SW_ID: u8 = 0x0A;

const FEAT_DEVICE_NAME: u16 = 0x0005;
const FEAT_BATTERY_STATUS: u16 = 0x1000;
const FEAT_BATTERY_VOLTAGE: u16 = 0x1001;
const FEAT_UNIFIED_BATTERY: u16 = 0x1004;

/// Keep last-known reading while receiver stays plugged in & peripheral enters idle sleep.
const SLEEP_CACHE_TTL_SECS: f64 = 1800.0;

#[derive(Clone)]
struct Cached24gEntry {
    receiver_key: (u16, u16),
    device: BluetoothDeviceInfo,
    seen_at: f64,
}

static HID24G_CACHE: Lazy<Mutex<HashMap<String, Cached24gEntry>>> =
    Lazy::new(|| Mutex::new(HashMap::new()));

/// Build a deterministic 12-hex locally-administered synthetic ID (`F2 + VID + PID + slot`)
/// so pinning, tray target persistence, and `normalize_mac()` work seamlessly without colliding
/// with real IEEE Bluetooth MAC addresses.
pub fn make_hid24g_id(vid: u16, pid: u16, slot: u8) -> String {
    format!("F2{:04X}{:04X}{:02X}", vid, pid, slot)
}

/// Convert Logitech HID++ `DeviceName` func `0x02` device-type enum into `DeviceCategory`.
pub fn logitech_device_type_to_category(dev_type: u8, name: &str) -> DeviceCategory {
    match dev_type {
        0 | 2 => DeviceCategory::Keyboard, // Keyboard / Numpad
        3 | 4 | 5 => DeviceCategory::Mouse, // Mouse / Touchpad / Trackball
        8 => DeviceCategory::Headphones,   // Headset
        _ => infer_category(name, false, &[], None),
    }
}

/// Parse Logitech HID++ `UnifiedBattery (0x1004)` `get_status (func 0x01)` response payload.
/// Returns `(level_percent, is_charging)`.
pub fn parse_unified_battery_reply(reply: &[u8]) -> Option<(u8, bool)> {
    if reply.len() < 7 {
        return None;
    }
    let soc = reply[4];
    let level_flags = reply[5];
    let status = reply[6];
    let level = if (1..=100).contains(&soc) {
        soc
    } else if (level_flags & 0x08) != 0 {
        90
    } else if (level_flags & 0x04) != 0 {
        60
    } else if (level_flags & 0x02) != 0 {
        20
    } else if (level_flags & 0x01) != 0 {
        5
    } else {
        return None;
    };
    let is_charging = matches!(status, 1 | 2 | 4);
    Some((level.min(100), is_charging))
}

/// Parse Logitech HID++ `BatteryStatus (0x1000)` `getBatteryLevelStatus (func 0x00)` response.
/// Returns `(level_percent, is_charging)`.
pub fn parse_battery_status_reply(reply: &[u8]) -> Option<(u8, bool)> {
    if reply.len() < 7 {
        return None;
    }
    let level = reply[4];
    let status = reply[6];
    if level == 0 || level > 100 {
        return None;
    }
    // 0=discharging, 1=recharging, 2=almost_full, 3=charged, 4=slow_recharge
    let is_charging = matches!(status, 1 | 2 | 4);
    Some((level, is_charging))
}

/// Convert Logitech `BatteryVoltage (0x1001)` millivolts to percentage via standard Li-ion curve.
pub fn parse_logitech_voltage_mv(mv: u16, flags: u8) -> Option<(u8, bool)> {
    if mv < 1000 || mv > 5500 {
        return None;
    }
    let is_charging = (flags & 0x80) != 0;
    // Standard Solaar / libratbag Logitech Li-ion discharge table (mV -> %)
    const TABLE: &[(u16, u8)] = &[
        (4186, 100),
        (4067, 90),
        (3989, 80),
        (3922, 70),
        (3859, 60),
        (3811, 50),
        (3778, 40),
        (3751, 30),
        (3717, 20),
        (3671, 10),
        (3646, 5),
        (3500, 0),
    ];
    let pct = if mv >= TABLE[0].0 {
        100
    } else if mv <= TABLE[TABLE.len() - 1].0 {
        0
    } else {
        let mut out = 0u8;
        for w in TABLE.windows(2) {
            let (hi_mv, hi_pct) = w[0];
            let (lo_mv, lo_pct) = w[1];
            if mv <= hi_mv && mv >= lo_mv {
                let span = (hi_mv - lo_mv).max(1) as u32;
                let frac = (mv - lo_mv) as u32;
                out = lo_pct + ((frac * (hi_pct - lo_pct) as u32) / span) as u8;
                break;
            }
        }
        out
    };
    Some((pct, is_charging))
}

struct EnumeratedHid {
    path: String,
    vid: u16,
    pid: u16,
    product: String,
    usage_page: u16,
    input_len: u16,
    output_len: u16,
    feature_len: u16,
}

fn enumerate_usb_hid_interfaces() -> Vec<EnumeratedHid> {
    let mut out = Vec::new();
    unsafe {
        let hid_guid = HidD_GetHidGuid();
        let Ok(dev_info) = SetupDiGetClassDevsW(
            Some(&hid_guid),
            PCWSTR::null(),
            None,
            DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
        ) else {
            return out;
        };

        let mut idx: u32 = 0;
        let mut iface = SP_DEVICE_INTERFACE_DATA {
            cbSize: std::mem::size_of::<SP_DEVICE_INTERFACE_DATA>() as u32,
            ..Default::default()
        };

        while SetupDiEnumDeviceInterfaces(dev_info, None, &hid_guid, idx, &mut iface).is_ok() {
            idx += 1;
            let mut req_size: u32 = 0;
            let _ = SetupDiGetDeviceInterfaceDetailW(
                dev_info,
                &iface,
                None,
                0,
                Some(&mut req_size),
                None,
            );
            if req_size < 8 {
                continue;
            }
            let mut buf = vec![0u8; req_size as usize];
            let detail = buf.as_mut_ptr() as *mut SP_DEVICE_INTERFACE_DETAIL_DATA_W;
            (*detail).cbSize = std::mem::size_of::<SP_DEVICE_INTERFACE_DETAIL_DATA_W>() as u32;
            if SetupDiGetDeviceInterfaceDetailW(
                dev_info,
                &iface,
                Some(detail),
                req_size,
                None,
                None,
            )
            .is_err()
            {
                continue;
            }
            let path_ptr = &(*detail).DevicePath as *const u16;
            let max_u16 = (req_size as usize - 4) / 2;
            let slice = std::slice::from_raw_parts(path_ptr, max_u16);
            let nul = slice.iter().position(|&c| c == 0).unwrap_or(slice.len());
            let path = String::from_utf16_lossy(&slice[..nul]);

            // Only consider physical USB HID interfaces; skip Bluetooth Classic & BLE HID
            let lower = path.to_ascii_lowercase();
            if lower.contains("bthle") || lower.contains("bthenum") || !lower.contains("hid#vid_") {
                continue;
            }

            let wide: Vec<u16> = path.encode_utf16().chain(std::iter::once(0)).collect();
            let Ok(h) = CreateFileW(
                PCWSTR(wide.as_ptr()),
                0, // metadata-only open first
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                HANDLE::default(),
            ) else {
                continue;
            };
            if h.is_invalid() || h == INVALID_HANDLE_VALUE {
                continue;
            }

            let mut attrs = HIDD_ATTRIBUTES {
                Size: std::mem::size_of::<HIDD_ATTRIBUTES>() as u32,
                ..Default::default()
            };
            if HidD_GetAttributes(h, &mut attrs).as_bool() {
                let mut prod_buf = [0u16; 128];
                let product = if HidD_GetProductString(
                    h,
                    prod_buf.as_mut_ptr() as *mut c_void,
                    (prod_buf.len() * 2) as u32,
                )
                .as_bool()
                {
                    let nul = prod_buf
                        .iter()
                        .position(|&c| c == 0)
                        .unwrap_or(prod_buf.len());
                    String::from_utf16_lossy(&prod_buf[..nul]).trim().to_string()
                } else {
                    String::new()
                };

                let mut pp = PHIDP_PREPARSED_DATA::default();
                if HidD_GetPreparsedData(h, &mut pp).as_bool() {
                    let mut caps = HIDP_CAPS::default();
                    if HidP_GetCaps(pp, &mut caps) == HIDP_STATUS_SUCCESS {
                        out.push(EnumeratedHid {
                            path,
                            vid: attrs.VendorID,
                            pid: attrs.ProductID,
                            product,
                            usage_page: caps.UsagePage,
                            input_len: caps.InputReportByteLength,
                            output_len: caps.OutputReportByteLength,
                            feature_len: caps.FeatureReportByteLength,
                        });
                    }
                    let _ = HidD_FreePreparsedData(pp);
                }
            }
            let _ = CloseHandle(h);
        }

        let _ = SetupDiDestroyDeviceInfoList(dev_info);
    }
    out
}

unsafe fn write_overlapped(handle: HANDLE, ev: HANDLE, data: &[u8], timeout_ms: u32) -> bool {
    let _ = ResetEvent(ev);
    let mut ov = OVERLAPPED {
        hEvent: ev,
        ..Default::default()
    };
    let mut written = 0u32;
    match WriteFile(handle, Some(data), Some(&mut written), Some(&mut ov)) {
        Ok(()) => true,
        Err(_) => {
            if GetLastError() == ERROR_IO_PENDING {
                if WaitForSingleObject(ev, timeout_ms) == WAIT_OBJECT_0 {
                    GetOverlappedResult(handle, &ov, &mut written, false).is_ok()
                } else {
                    let _ = CancelIo(handle);
                    let _ = GetOverlappedResult(handle, &ov, &mut written, true);
                    false
                }
            } else {
                false
            }
        }
    }
}

unsafe fn read_overlapped(
    handle: HANDLE,
    ev: HANDLE,
    buf: &mut [u8],
    timeout_ms: u32,
) -> Option<usize> {
    let _ = ResetEvent(ev);
    let mut ov = OVERLAPPED {
        hEvent: ev,
        ..Default::default()
    };
    let mut read_n = 0u32;
    match ReadFile(handle, Some(buf), Some(&mut read_n), Some(&mut ov)) {
        Ok(()) => Some(read_n as usize),
        Err(_) => {
            if GetLastError() == ERROR_IO_PENDING {
                if WaitForSingleObject(ev, timeout_ms) == WAIT_OBJECT_0 {
                    if GetOverlappedResult(handle, &ov, &mut read_n, false).is_ok() {
                        Some(read_n as usize)
                    } else {
                        None
                    }
                } else {
                    let _ = CancelIo(handle);
                    let _ = GetOverlappedResult(handle, &ov, &mut read_n, true);
                    None
                }
            } else {
                None
            }
        }
    }
}

unsafe fn hidpp_exchange(
    handle: HANDLE,
    ev: HANDLE,
    dev_idx: u8,
    feat_idx: u8,
    func: u8,
    params: &[u8],
    timeout_ms: u64,
) -> Option<[u8; HIDPP_LONG_LEN]> {
    let mut req = [0u8; HIDPP_LONG_LEN];
    req[0] = HIDPP_LONG_REPORT_ID;
    req[1] = dev_idx;
    req[2] = feat_idx;
    req[3] = ((func & 0x0F) << 4) | (HIDPP_SW_ID & 0x0F);
    let n = params.len().min(HIDPP_LONG_LEN - 4);
    req[4..4 + n].copy_from_slice(&params[..n]);

    if !write_overlapped(handle, ev, &req, 200) {
        return None;
    }

    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    let mut buf = [0u8; HIDPP_LONG_LEN];
    while Instant::now() < deadline {
        let rem = deadline
            .saturating_duration_since(Instant::now())
            .as_millis()
            .max(1) as u32;
        let Some(got) = read_overlapped(handle, ev, &mut buf, rem) else {
            return None;
        };
        if got >= 7
            && (buf[0] == HIDPP_LONG_REPORT_ID || buf[0] == HIDPP_SHORT_REPORT_ID)
            && buf[1] == dev_idx
        {
            // HID++ 1.0 (0x8F) or HID++ 2.0 (0xFF) error response
            if buf[2] == 0x8F || buf[2] == 0xFF {
                return Some(buf);
            }
            if buf[2] == feat_idx && (buf[3] & 0x0F) == HIDPP_SW_ID {
                return Some(buf);
            }
        }
    }
    None
}

unsafe fn hidpp_find_feature(handle: HANDLE, ev: HANDLE, dev_idx: u8, feat_id: u16) -> u8 {
    let params = [(feat_id >> 8) as u8, (feat_id & 0xFF) as u8];
    match hidpp_exchange(handle, ev, dev_idx, 0x00, 0x00, &params, 250) {
        Some(r) if r[2] == 0x00 => r[4],
        _ => 0,
    }
}

fn probe_logitech_hidpp_interface(iface: &EnumeratedHid) -> Vec<BluetoothDeviceInfo> {
    let mut found = Vec::new();
    let wide: Vec<u16> = iface
        .path
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();

    unsafe {
        let Ok(handle) = CreateFileW(
            PCWSTR(wide.as_ptr()),
            (GENERIC_READ | GENERIC_WRITE).0,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED,
            HANDLE::default(),
        ) else {
            return found;
        };
        if handle.is_invalid() || handle == INVALID_HANDLE_VALUE {
            return found;
        }

        let Ok(ev) = CreateEventW(None, true, false, PCWSTR::null()) else {
            let _ = CloseHandle(handle);
            return found;
        };

        // Probe wireless receiver slots 1..=6 first; fall back to direct device 0xFF if none found.
        let mut slots_to_try: Vec<u8> = (1..=6).collect();
        let mut any_slot_online = false;

        for pass in 0..2 {
            if pass == 1 {
                if any_slot_online {
                    break;
                }
                slots_to_try = vec![0xFF];
            }

            for &slot in &slots_to_try {
                // Fast ping: IRoot (0x00) getProtocolVersion (func 0x01)
                let Some(ping) = hidpp_exchange(handle, ev, slot, 0x00, 0x01, &[0, 0, 0xAA], 160)
                else {
                    continue;
                };
                if ping[2] == 0x8F || ping[2] == 0xFF || ping[4] < 2 {
                    continue;
                }
                any_slot_online = true;

                // Query device name & hardware type via feature 0x0005
                let mut dev_name = String::new();
                let mut dev_type: u8 = 0xFF;
                let name_idx = hidpp_find_feature(handle, ev, slot, FEAT_DEVICE_NAME);
                if name_idx != 0 {
                    if let Some(len_r) = hidpp_exchange(handle, ev, slot, name_idx, 0x00, &[], 220)
                    {
                        if len_r[2] == name_idx {
                            let total = (len_r[4] as usize).min(64);
                            let mut raw_name = Vec::with_capacity(total);
                            let mut off = 0usize;
                            while off < total {
                                if let Some(chunk) = hidpp_exchange(
                                    handle,
                                    ev,
                                    slot,
                                    name_idx,
                                    0x01,
                                    &[off as u8],
                                    220,
                                ) {
                                    if chunk[2] != name_idx {
                                        break;
                                    }
                                    let take = (total - off).min(16);
                                    raw_name.extend_from_slice(&chunk[4..4 + take]);
                                    off += take;
                                } else {
                                    break;
                                }
                            }
                            dev_name = String::from_utf8_lossy(&raw_name)
                                .trim_matches(|c: char| c == '\0' || c.is_whitespace())
                                .to_string();
                        }
                    }
                    if let Some(type_r) = hidpp_exchange(handle, ev, slot, name_idx, 0x02, &[], 200)
                    {
                        if type_r[2] == name_idx {
                            dev_type = type_r[4];
                        }
                    }
                }
                if dev_name.is_empty() {
                    dev_name = if !iface.product.is_empty() && iface.product != "USB Receiver" {
                        iface.product.clone()
                    } else {
                        format!("Logitech 2.4G ({:04X})", iface.pid)
                    };
                }

                // Query battery: UnifiedBattery (0x1004) -> BatteryStatus (0x1000) -> BatteryVoltage (0x1001)
                let mut battery_reading: Option<(u8, bool)> = None;
                let ub_idx = hidpp_find_feature(handle, ev, slot, FEAT_UNIFIED_BATTERY);
                if ub_idx != 0 {
                    if let Some(r) = hidpp_exchange(handle, ev, slot, ub_idx, 0x01, &[], 250) {
                        if r[2] == ub_idx {
                            battery_reading = parse_unified_battery_reply(&r);
                        }
                    }
                }
                if battery_reading.is_none() {
                    let bs_idx = hidpp_find_feature(handle, ev, slot, FEAT_BATTERY_STATUS);
                    if bs_idx != 0 {
                        if let Some(r) = hidpp_exchange(handle, ev, slot, bs_idx, 0x00, &[], 250) {
                            if r[2] == bs_idx {
                                battery_reading = parse_battery_status_reply(&r);
                            }
                        }
                    }
                }
                if battery_reading.is_none() {
                    let bv_idx = hidpp_find_feature(handle, ev, slot, FEAT_BATTERY_VOLTAGE);
                    if bv_idx != 0 {
                        if let Some(r) = hidpp_exchange(handle, ev, slot, bv_idx, 0x00, &[], 250) {
                            if r[2] == bv_idx {
                                let mv = ((r[4] as u16) << 8) | (r[5] as u16);
                                battery_reading = parse_logitech_voltage_mv(mv, r[6]);
                            }
                        }
                    }
                }

                let id = make_hid24g_id(iface.vid, iface.pid, slot);
                let category = logitech_device_type_to_category(dev_type, &dev_name);
                let mut dev = BluetoothDeviceInfo::new(id, dev_name);
                dev.formatted_mac = format!("USB {:04X}:{:04X}", iface.vid, iface.pid);
                dev.protocol = DeviceProtocol::Hid24g;
                dev.category = category;
                dev.state = ConnectionState::Connected;
                dev.is_paired = true;
                dev.is_audio = matches!(category, DeviceCategory::Headphones | DeviceCategory::Earbuds);
                dev.vendor_protocol = "hidpp2".to_string();
                dev.vendor_label = "2.4G · HID++".to_string();
                dev.supports_anc = false;
                dev.supported_anc_modes = Vec::new();
                dev.anc_mode = AncMode::Unknown;

                if let Some((lvl, charging)) = battery_reading {
                    dev.battery = Some(BatteryInfo {
                        level: Some(lvl),
                        is_charging: charging,
                        source: BatterySource::Hid24g,
                        protocol_label: "2.4G · HID++".to_string(),
                        updated_at: now_epoch_secs(),
                        ..Default::default()
                    });
                }

                found.push(dev);
            }
        }

        let _ = CloseHandle(ev);
        let _ = CloseHandle(handle);
    }
    found
}

/// Generic fallback: read standard USB HID Battery Strength (`UP 0x06 / U 0x20`)
/// or Power Battery RemainingCapacity (`UP 0x85 / U 0x66`) via Feature Report.
fn probe_standard_hid_battery(iface: &EnumeratedHid) -> Option<BluetoothDeviceInfo> {
    if iface.feature_len < 2 || iface.vid == LOGITECH_VID {
        return None;
    }
    let wide: Vec<u16> = iface
        .path
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();

    unsafe {
        let Ok(handle) = CreateFileW(
            PCWSTR(wide.as_ptr()),
            GENERIC_READ.0,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            HANDLE::default(),
        ) else {
            return None;
        };
        if handle.is_invalid() || handle == INVALID_HANDLE_VALUE {
            return None;
        }

        let mut pp = PHIDP_PREPARSED_DATA::default();
        if !HidD_GetPreparsedData(handle, &mut pp).as_bool() {
            let _ = CloseHandle(handle);
            return None;
        }

        let mut caps = HIDP_CAPS::default();
        let mut result = None;
        if HidP_GetCaps(pp, &mut caps) == HIDP_STATUS_SUCCESS && caps.NumberFeatureValueCaps > 0 {
            let mut count = caps.NumberFeatureValueCaps;
            let mut vcaps = vec![HIDP_VALUE_CAPS::default(); count as usize];
            if HidP_GetValueCaps(HidP_Feature, vcaps.as_mut_ptr(), &mut count, pp)
                == HIDP_STATUS_SUCCESS
            {
                for vc in &vcaps[..count as usize] {
                    let usage = if vc.IsRange.as_bool() {
                        vc.Anonymous.Range.UsageMin
                    } else {
                        vc.Anonymous.NotRange.Usage
                    };
                    let is_bat = (vc.UsagePage == 0x0006 && usage == 0x0020)
                        || (vc.UsagePage == 0x0085 && usage == 0x0066);
                    if !is_bat {
                        continue;
                    }
                    let mut feat_buf = vec![0u8; iface.feature_len as usize];
                    feat_buf[0] = vc.ReportID;
                    if HidD_GetFeature(
                        handle,
                        feat_buf.as_mut_ptr() as *mut c_void,
                        feat_buf.len() as u32,
                    )
                    .as_bool()
                    {
                        let mut raw_val: u32 = 0;
                        if HidP_GetUsageValue(
                            HidP_Feature,
                            vc.UsagePage,
                            0,
                            usage,
                            &mut raw_val,
                            pp,
                            &feat_buf,
                        ) == HIDP_STATUS_SUCCESS
                        {
                            let max_v = if vc.LogicalMax > vc.LogicalMin {
                                (vc.LogicalMax - vc.LogicalMin) as u32
                            } else {
                                100
                            };
                            let pct = if max_v == 100 {
                                raw_val.min(100) as u8
                            } else {
                                ((raw_val.saturating_sub(vc.LogicalMin.max(0) as u32) * 100)
                                    / max_v.max(1))
                                .min(100) as u8
                            };
                            let name = if !iface.product.is_empty() {
                                iface.product.clone()
                            } else {
                                format!("2.4G Wireless ({:04X}:{:04X})", iface.vid, iface.pid)
                            };
                            let id = make_hid24g_id(iface.vid, iface.pid, 0);
                            let category = infer_category(&name, false, &[], None);
                            let mut dev = BluetoothDeviceInfo::new(id, name);
                            dev.formatted_mac = format!("USB {:04X}:{:04X}", iface.vid, iface.pid);
                            dev.protocol = DeviceProtocol::Hid24g;
                            dev.category = category;
                            dev.state = ConnectionState::Connected;
                            dev.is_paired = true;
                            dev.vendor_protocol = "hid_battery".to_string();
                            dev.vendor_label = "2.4G".to_string();
                            dev.supports_anc = false;
                            dev.supported_anc_modes = Vec::new();
                            dev.battery = Some(BatteryInfo {
                                level: Some(pct),
                                is_charging: false,
                                source: BatterySource::Hid24g,
                                protocol_label: "2.4G".to_string(),
                                updated_at: now_epoch_secs(),
                                ..Default::default()
                            });
                            result = Some(dev);
                            break;
                        }
                    }
                }
            }
        }

        let _ = HidD_FreePreparsedData(pp);
        let _ = CloseHandle(handle);
        result
    }
}

/// Synchronously discover connected 2.4GHz USB HID wireless peripherals and read their battery.
/// Intended to be invoked inside `tokio::task::spawn_blocking`.
pub fn probe_24g_devices() -> Vec<BluetoothDeviceInfo> {
    let interfaces = enumerate_usb_hid_interfaces();
    let now = now_epoch_secs();

    let mut present_receivers: HashSet<(u16, u16)> = HashSet::new();
    let mut probed: HashMap<String, BluetoothDeviceInfo> = HashMap::new();
    let mut seen_logi_paths: HashSet<String> = HashSet::new();

    for iface in &interfaces {
        present_receivers.insert((iface.vid, iface.pid));

        // 1. Logitech HID++ 2.0 (UsagePage 0xFF00, 20-byte Long Report)
        if iface.vid == LOGITECH_VID
            && iface.usage_page == 0xFF00
            && iface.input_len == HIDPP_LONG_LEN as u16
            && iface.output_len == HIDPP_LONG_LEN as u16
            && seen_logi_paths.insert(iface.path.clone())
        {
            for dev in probe_logitech_hidpp_interface(iface) {
                probed.insert(dev.address.clone(), dev);
            }
            continue;
        }

        // 2. Standard USB HID Battery Feature Report fallback
        if let Some(dev) = probe_standard_hid_battery(iface) {
            probed.entry(dev.address.clone()).or_insert(dev);
        }
    }

    // Merge with sleep-persistence cache: keep last-known battery if receiver is still plugged in
    if let Ok(mut cache) = HID24G_CACHE.lock() {
        for (addr, dev) in &probed {
            if let Some(rk) = parse_receiver_key_from_id(addr) {
                cache.insert(
                    addr.clone(),
                    Cached24gEntry {
                        receiver_key: rk,
                        device: dev.clone(),
                        seen_at: now,
                    },
                );
            }
        }
        cache.retain(|_, entry| {
            present_receivers.contains(&entry.receiver_key)
                && (now - entry.seen_at) <= SLEEP_CACHE_TTL_SECS
        });
        for (addr, entry) in cache.iter() {
            probed
                .entry(addr.clone())
                .or_insert_with(|| entry.device.clone());
        }
    }

    let mut result: Vec<BluetoothDeviceInfo> = probed.into_values().collect();
    result.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()));
    result
}

fn parse_receiver_key_from_id(id: &str) -> Option<(u16, u16)> {
    if id.len() != 12 || !id.starts_with("F2") {
        return None;
    }
    let vid = u16::from_str_radix(&id[2..6], 16).ok()?;
    let pid = u16::from_str_radix(&id[6..10], 16).ok()?;
    Some((vid, pid))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_hid24g_id_format_and_roundtrip() {
        let id = make_hid24g_id(0x046D, 0xC53F, 1);
        assert_eq!(id, "F2046DC53F01");
        assert_eq!(id.len(), 12);
        assert_eq!(parse_receiver_key_from_id(&id), Some((0x046D, 0xC53F)));
    }

    #[test]
    fn test_logitech_battery_parsers() {
        // UnifiedBattery (0x1004): 78% recharging
        let ub = [0x11, 0x01, 0x06, 0x1A, 78, 0x04, 0x01];
        assert_eq!(parse_unified_battery_reply(&ub), Some((78, true)));

        // UnifiedBattery coarse flags only (soc=0, flags=good 0x04, discharging)
        let ub_coarse = [0x11, 0x01, 0x06, 0x1A, 0, 0x04, 0x00];
        assert_eq!(parse_unified_battery_reply(&ub_coarse), Some((60, false)));

        // BatteryStatus (0x1000): G304 Lightspeed real capture (90%, discharging)
        let bs = [0x11, 0x01, 0x05, 0x0A, 90, 50, 0x00];
        assert_eq!(parse_battery_status_reply(&bs), Some((90, false)));

        // BatteryVoltage (0x1001): 4067 mV -> 90%, external power bit set
        assert_eq!(parse_logitech_voltage_mv(4067, 0x80), Some((90, true)));
        assert_eq!(parse_logitech_voltage_mv(3811, 0x00), Some((50, false)));
    }

    #[test]
    fn test_logitech_device_type_mapping() {
        assert_eq!(
            logitech_device_type_to_category(3, "G304 Lightspeed"),
            DeviceCategory::Mouse
        );
        assert_eq!(
            logitech_device_type_to_category(0, "MX Mechanical"),
            DeviceCategory::Keyboard
        );
        assert_eq!(
            logitech_device_type_to_category(8, "PRO X 2"),
            DeviceCategory::Headphones
        );
    }
}
