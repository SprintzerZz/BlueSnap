//! Native Win32 layer: sub-20ms SetupAPI PnP battery, cached Classic enum, Core Audio KS connect,
//! IPolicyConfig default audio output switch, and Windows 11 DWM rounded window chrome.

use crate::models::{mac_to_u64, normalize_mac, normalize_mac_u64};
use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::ffi::{c_void, OsString};
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use windows::core::{GUID, HRESULT, PCWSTR, PWSTR};
use windows::Win32::Devices::Bluetooth::{
    BluetoothFindDeviceClose, BluetoothFindFirstDevice, BluetoothFindFirstRadio,
    BluetoothFindNextDevice, BluetoothFindRadioClose, BluetoothGetDeviceInfo,
    BluetoothSetServiceState, BLUETOOTH_DEVICE_INFO, BLUETOOTH_DEVICE_SEARCH_PARAMS,
    BLUETOOTH_FIND_RADIO_PARAMS, BLUETOOTH_SERVICE_DISABLE, BLUETOOTH_SERVICE_ENABLE,
};
use windows::Win32::Devices::DeviceAndDriverInstallation::{
    SetupDiDestroyDeviceInfoList, SetupDiEnumDeviceInfo, SetupDiGetClassDevsW,
    SetupDiGetDeviceInstanceIdW, SetupDiGetDevicePropertyW, DIGCF_ALLCLASSES, DIGCF_PRESENT,
    HDEVINFO, SP_DEVINFO_DATA,
};
use windows::Win32::Devices::Properties::{DEVPROPTYPE, DEVPROPKEY};
use windows::Win32::Foundation::{CloseHandle, HANDLE, HWND, POINT, S_FALSE, S_OK};
use windows::Win32::Graphics::Dwm::{
    DwmSetWindowAttribute, DWMWA_BORDER_COLOR, DWMWA_USE_IMMERSIVE_DARK_MODE,
    DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND,
};
use windows::Win32::Graphics::Gdi::{
    GetMonitorInfoW, MonitorFromPoint, MONITORINFO, MONITOR_DEFAULTTONEAREST,
};
use windows::Win32::Media::Audio::{
    eAll, IDeviceTopology, IMMDeviceEnumerator, MMDeviceEnumerator, DEVICE_STATE,
    DEVICE_STATE_ACTIVE, DEVICE_STATE_UNPLUGGED,
};
use windows::Win32::Media::KernelStreaming::{
    IKsControl, KSIDENTIFIER, KSIDENTIFIER_0, KSIDENTIFIER_0_0, KSPROPERTY_TYPE_GET,
};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_ALL,
    COINIT_MULTITHREADED,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetCursorPos, GetWindowLongW, SetWindowLongW, SetWindowPos, GWL_STYLE, SWP_FRAMECHANGED,
    SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, WS_BORDER, WS_CAPTION, WS_DLGFRAME,
    WS_THICKFRAME,
};

// ---------------------------------------------------------------------------
// MAC Extraction from Windows PnP / Core Audio IDs
// ---------------------------------------------------------------------------

static MAC_SEP_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?i)([0-9A-F]{2}[:-]){5}[0-9A-F]{2}").unwrap());
static MAC_IN_INSTANCE_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?i)(?:DEV_|BLUETOOTHDEVICE_|_|&)([0-9A-F]{12})(?:[^0-9A-F]|$)").unwrap());

const IGNORED_12HEX: &[&str] = &["000000000000", "00805F9B34FB", "FFFFFFFFFFFF"];

pub fn extract_mac_from_id(text: &str) -> Option<String> {
    if text.is_empty() {
        return None;
    }
    let upper = text.to_ascii_uppercase();
    if let Some(m) = MAC_SEP_RE.find(&upper) {
        let cand = normalize_mac(m.as_str());
        if !IGNORED_12HEX.contains(&cand.as_str()) {
            return Some(cand);
        }
    }
    let matches: Vec<String> = MAC_IN_INSTANCE_RE
        .captures_iter(&upper)
        .filter_map(|c| c.get(1).map(|m| m.as_str().to_string()))
        .collect();
    for cand in matches.into_iter().rev() {
        if !IGNORED_12HEX.contains(&cand.as_str()) {
            return Some(cand);
        }
    }
    None
}

fn to_wide_null(s: &str) -> Vec<u16> {
    OsString::from(s).encode_wide().chain(std::iter::once(0)).collect()
}

unsafe fn pwstr_to_string_and_free(ptr: PWSTR) -> String {
    if ptr.is_null() {
        return String::new();
    }
    let s = ptr.to_string().unwrap_or_default();
    CoTaskMemFree(Some(ptr.0 as *const c_void));
    s
}

// ---------------------------------------------------------------------------
// SetupAPI DEVPKEY_Bluetooth_Battery (<20ms)
// ---------------------------------------------------------------------------

const DEVPKEY_DEVICE_FRIENDLY_NAME: DEVPROPKEY = DEVPROPKEY {
    fmtid: GUID::from_u128(0xA45C254E_DF1C_4EFD_8020_67D146A850E0),
    pid: 14,
};
const DEVPKEY_DEVICE_DESC: DEVPROPKEY = DEVPROPKEY {
    fmtid: GUID::from_u128(0xA45C254E_DF1C_4EFD_8020_67D146A850E0),
    pid: 2,
};
const DEVPKEY_DEVICE_CONTAINER_ID: DEVPROPKEY = DEVPROPKEY {
    fmtid: GUID::from_u128(0x8C7ED206_3F8A_4827_B3AB_AE9E1FAEFC6C),
    pid: 2,
};
const DEVPKEY_BLUETOOTH_DEVICE_ADDRESS: DEVPROPKEY = DEVPROPKEY {
    fmtid: GUID::from_u128(0x2BD67D8B_8BEB_48D5_87E0_6CDA3428040A),
    pid: 1,
};
const DEVPKEY_BLUETOOTH_BATTERY: DEVPROPKEY = DEVPROPKEY {
    fmtid: GUID::from_u128(0x104EA319_6EE2_4701_BD47_8DDBF425BBE5),
    pid: 2,
};

#[derive(Debug, Clone)]
pub struct PnpBatteryEntry {
    pub mac: String,
    pub battery: u8,
    pub friendly_name: String,
    pub instance_id: String,
    pub container_id: String,
}

unsafe fn get_dev_prop_bytes(
    hdev: HDEVINFO,
    dev_info: &SP_DEVINFO_DATA,
    key: &DEVPROPKEY,
) -> Option<Vec<u8>> {
    let mut prop_type = DEVPROPTYPE::default();
    let mut req_size = 0u32;
    let _ = SetupDiGetDevicePropertyW(
        hdev,
        dev_info,
        key,
        &mut prop_type,
        None,
        Some(&mut req_size),
        0,
    );
    if req_size == 0 {
        return None;
    }
    let mut buf = vec![0u8; req_size as usize];
    if SetupDiGetDevicePropertyW(
        hdev,
        dev_info,
        key,
        &mut prop_type,
        Some(&mut buf),
        Some(&mut req_size),
        0,
    )
    .is_ok()
    {
        buf.truncate(req_size as usize);
        Some(buf)
    } else {
        None
    }
}

unsafe fn get_dev_prop_str(
    hdev: HDEVINFO,
    dev_info: &SP_DEVINFO_DATA,
    key: &DEVPROPKEY,
) -> String {
    let Some(raw) = get_dev_prop_bytes(hdev, dev_info, key) else {
        return String::new();
    };
    let u16s: Vec<u16> = raw
        .chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]]))
        .take_while(|&v| v != 0)
        .collect();
    OsString::from_wide(&u16s).to_string_lossy().into_owned()
}

unsafe fn get_dev_prop_guid(
    hdev: HDEVINFO,
    dev_info: &SP_DEVINFO_DATA,
    key: &DEVPROPKEY,
) -> String {
    let Some(raw) = get_dev_prop_bytes(hdev, dev_info, key) else {
        return String::new();
    };
    if raw.len() < 16 {
        return String::new();
    }
    let d1 = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let d2 = u16::from_le_bytes([raw[4], raw[5]]);
    let d3 = u16::from_le_bytes([raw[6], raw[7]]);
    let mut d4 = [0u8; 8];
    d4.copy_from_slice(&raw[8..16]);
    format!("{:?}", GUID::from_values(d1, d2, d3, d4))
}

unsafe fn get_instance_id(hdev: HDEVINFO, dev_info: &SP_DEVINFO_DATA) -> String {
    let mut req = 0u32;
    let _ = SetupDiGetDeviceInstanceIdW(hdev, dev_info, None, Some(&mut req));
    if req == 0 {
        return String::new();
    }
    let mut buf = vec![0u16; req as usize];
    if SetupDiGetDeviceInstanceIdW(hdev, dev_info, Some(&mut buf), Some(&mut req)).is_ok() {
        let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
        OsString::from_wide(&buf[..len]).to_string_lossy().into_owned()
    } else {
        String::new()
    }
}

pub fn read_pnp_batteries() -> HashMap<String, PnpBatteryEntry> {
    let mut container_to_mac: HashMap<String, String> = HashMap::new();
    let mut pending: Vec<(Option<String>, String, u8, String, String)> = Vec::new();

    for enumerator in ["BTHENUM", "BTHLE", "BTHLEDEVICE"] {
        let wide_enum = to_wide_null(enumerator);
        let Ok(hdev) = (unsafe {
            SetupDiGetClassDevsW(
                None,
                PCWSTR(wide_enum.as_ptr()),
                HWND::default(),
                DIGCF_ALLCLASSES | DIGCF_PRESENT,
            )
        }) else {
            continue;
        };
        if hdev.is_invalid() {
            continue;
        }

        let mut idx = 0u32;
        loop {
            let mut dev_info = SP_DEVINFO_DATA {
                cbSize: std::mem::size_of::<SP_DEVINFO_DATA>() as u32,
                ..Default::default()
            };
            if unsafe { SetupDiEnumDeviceInfo(hdev, idx, &mut dev_info) }.is_err() {
                break;
            }
            idx += 1;

            let inst_id = unsafe { get_instance_id(hdev, &dev_info) };
            let container_id =
                unsafe { get_dev_prop_guid(hdev, &dev_info, &DEVPKEY_DEVICE_CONTAINER_ID) };

            let addr_str =
                unsafe { get_dev_prop_str(hdev, &dev_info, &DEVPKEY_BLUETOOTH_DEVICE_ADDRESS) };
            let norm_addr = normalize_mac(&addr_str);
            let mac = if norm_addr.len() == 12 {
                Some(norm_addr)
            } else {
                extract_mac_from_id(&inst_id)
            };

            if let Some(ref m) = mac {
                if !container_id.is_empty()
                    && !container_id.contains("00000000-0000-0000-0000-000000000000")
                {
                    container_to_mac
                        .entry(container_id.clone())
                        .or_insert_with(|| m.clone());
                }
            }

            if let Some(bat_raw) =
                unsafe { get_dev_prop_bytes(hdev, &dev_info, &DEVPKEY_BLUETOOTH_BATTERY) }
            {
                if let Some(&level) = bat_raw.first() {
                    if level <= 100 {
                        let mut name =
                            unsafe { get_dev_prop_str(hdev, &dev_info, &DEVPKEY_DEVICE_FRIENDLY_NAME) };
                        if name.is_empty() {
                            name = unsafe { get_dev_prop_str(hdev, &dev_info, &DEVPKEY_DEVICE_DESC) };
                        }
                        pending.push((mac, container_id, level, name, inst_id));
                    }
                }
            }
        }
        let _ = unsafe { SetupDiDestroyDeviceInfoList(hdev) };
    }

    let mut results: HashMap<String, PnpBatteryEntry> = HashMap::new();
    for (mac, container_id, level, name, inst_id) in pending {
        let Some(resolved) = mac.or_else(|| container_to_mac.get(&container_id).cloned()) else {
            continue;
        };
        let replace = match results.get(&resolved) {
            None => true,
            Some(prev) => prev.battery == 0 && level > 0,
        };
        if replace {
            results.insert(
                resolved.clone(),
                PnpBatteryEntry {
                    mac: resolved,
                    battery: level,
                    friendly_name: name,
                    instance_id: inst_id,
                    container_id,
                },
            );
        }
    }
    results
}

// ---------------------------------------------------------------------------
// Win32 BluetoothAPIs.dll (fast cached Classic enum + service toggle fallback)
// ---------------------------------------------------------------------------

const GUID_A2DP_SINK: GUID = GUID::from_u128(0x0000110B_0000_1000_8000_00805F9B34FB);
const GUID_HANDSFREE: GUID = GUID::from_u128(0x0000111E_0000_1000_8000_00805F9B34FB);
const GUID_HID: GUID = GUID::from_u128(0x00001124_0000_1000_8000_00805F9B34FB);

#[derive(Debug, Clone)]
pub struct ClassicDeviceRecord {
    pub mac: String,
    pub address_u64: u64,
    pub name: String,
    pub connected: bool,
    pub remembered: bool,
    pub authenticated: bool,
    pub cod: u32,
}

pub fn enum_win32_classic_devices(issue_inquiry: bool) -> Vec<ClassicDeviceRecord> {
    let mut results = Vec::new();
    unsafe {
        let params = BLUETOOTH_DEVICE_SEARCH_PARAMS {
            dwSize: std::mem::size_of::<BLUETOOTH_DEVICE_SEARCH_PARAMS>() as u32,
            fReturnAuthenticated: true.into(),
            fReturnRemembered: true.into(),
            fReturnConnected: true.into(),
            fReturnUnknown: issue_inquiry.into(),
            fIssueInquiry: issue_inquiry.into(),
            cTimeoutMultiplier: 2,
            hRadio: HANDLE::default(),
        };
        let mut info = BLUETOOTH_DEVICE_INFO {
            dwSize: std::mem::size_of::<BLUETOOTH_DEVICE_INFO>() as u32,
            ..Default::default()
        };
        let Ok(hfind) = BluetoothFindFirstDevice(&params, &mut info) else {
            return results;
        };
        loop {
            let addr = info.Address.Anonymous.ullLong;
            let mac = normalize_mac_u64(addr);
            let name_len = info
                .szName
                .iter()
                .position(|&c| c == 0)
                .unwrap_or(info.szName.len());
            let name = OsString::from_wide(&info.szName[..name_len])
                .to_string_lossy()
                .trim()
                .to_string();
            results.push(ClassicDeviceRecord {
                mac: mac.clone(),
                address_u64: addr,
                name: if name.is_empty() { mac } else { name },
                connected: info.fConnected.as_bool(),
                remembered: info.fRemembered.as_bool(),
                authenticated: info.fAuthenticated.as_bool(),
                cod: info.ulClassofDevice,
            });
            info = BLUETOOTH_DEVICE_INFO {
                dwSize: std::mem::size_of::<BLUETOOTH_DEVICE_INFO>() as u32,
                ..Default::default()
            };
            if BluetoothFindNextDevice(hfind, &mut info).is_err() {
                break;
            }
        }
        let _ = BluetoothFindDeviceClose(hfind);
    }
    results
}

pub fn toggle_classic_services(mac: &str, enable: bool, audio_only: bool) -> bool {
    let Some(addr_u64) = mac_to_u64(mac) else {
        return false;
    };
    unsafe {
        let radio_params = BLUETOOTH_FIND_RADIO_PARAMS {
            dwSize: std::mem::size_of::<BLUETOOTH_FIND_RADIO_PARAMS>() as u32,
        };
        let mut hradio = HANDLE::default();
        let Ok(hfind) = BluetoothFindFirstRadio(&radio_params, &mut hradio) else {
            return false;
        };
        let mut dev_info = BLUETOOTH_DEVICE_INFO {
            dwSize: std::mem::size_of::<BLUETOOTH_DEVICE_INFO>() as u32,
            ..Default::default()
        };
        dev_info.Address.Anonymous.ullLong = addr_u64;
        let _ = BluetoothGetDeviceInfo(hradio, &mut dev_info);

        let flag = if enable {
            BLUETOOTH_SERVICE_ENABLE
        } else {
            BLUETOOTH_SERVICE_DISABLE
        };
        let guids: &[GUID] = if audio_only {
            &[GUID_A2DP_SINK, GUID_HANDSFREE]
        } else {
            &[GUID_A2DP_SINK, GUID_HANDSFREE, GUID_HID]
        };
        let mut any_ok = false;
        for g in guids {
            if BluetoothSetServiceState(hradio, &dev_info, g, flag) == 0 {
                any_ok = true;
            }
        }
        let _ = CloseHandle(hradio);
        let _ = BluetoothFindRadioClose(hfind);
        any_ok
    }
}

// ---------------------------------------------------------------------------
// Core Audio COM + Kernel Streaming (KSPROPSETID_BtAudio) & IPolicyConfig
// ---------------------------------------------------------------------------

const KSPROPSETID_BTAUDIO: GUID = GUID::from_u128(0x7FA06C40_B8F6_4C7E_8556_E8C33A12E54D);
const KSPROPERTY_ONESHOT_RECONNECT: u32 = 0;
const KSPROPERTY_ONESHOT_DISCONNECT: u32 = 1;

const CLSID_POLICY_CONFIG_CLIENT: GUID = GUID::from_u128(0x870AF99C_171D_4F9E_AF0D_E63DF40C2BC9);
const IID_IPOLICY_CONFIG: GUID = GUID::from_u128(0xF8679F50_850A_41CF_9C72_430F290290C8);

struct ComGuard {
    need_uninit: bool,
}

impl ComGuard {
    fn init_mta() -> Self {
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        Self {
            need_uninit: hr == S_OK || hr == S_FALSE,
        }
    }
}

impl Drop for ComGuard {
    fn drop(&mut self) {
        if self.need_uninit {
            unsafe { CoUninitialize() };
        }
    }
}

#[derive(Debug, Clone)]
pub struct BluetoothAudioEndpoint {
    pub mac: String,
    pub endpoint_id: String,
    pub adapter_device_id: String,
    pub is_active: bool,
}

pub fn enumerate_bt_audio_endpoints() -> Vec<BluetoothAudioEndpoint> {
    let _com = ComGuard::init_mta();
    let mut endpoints = Vec::new();
    unsafe {
        let Ok(enumerator): Result<IMMDeviceEnumerator, _> =
            CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)
        else {
            return endpoints;
        };
        let Ok(collection) = enumerator.EnumAudioEndpoints(
            eAll,
            DEVICE_STATE(DEVICE_STATE_ACTIVE.0 | DEVICE_STATE_UNPLUGGED.0),
        ) else {
            return endpoints;
        };
        let Ok(count) = collection.GetCount() else {
            return endpoints;
        };
        for i in 0..count {
            let Ok(device) = collection.Item(i) else {
                continue;
            };
            let state = device.GetState().unwrap_or_default();
            let ep_id = device
                .GetId()
                .map(|p| pwstr_to_string_and_free(p))
                .unwrap_or_default();
            let Ok(topo) = device.Activate::<IDeviceTopology>(CLSCTX_ALL, None) else {
                continue;
            };
            let Ok(conn) = topo.GetConnector(0) else {
                continue;
            };
            let Ok(adapter_ptr) = conn.GetDeviceIdConnectedTo() else {
                continue;
            };
            let adapter_id = pwstr_to_string_and_free(adapter_ptr);
            if !adapter_id.to_ascii_lowercase().contains("bth") {
                continue;
            }
            if let Some(mac) = extract_mac_from_id(&adapter_id) {
                endpoints.push(BluetoothAudioEndpoint {
                    mac,
                    endpoint_id: ep_id,
                    adapter_device_id: adapter_id,
                    is_active: state == DEVICE_STATE_ACTIVE,
                });
            }
        }
    }
    endpoints
}

pub fn ks_audio_connect_disconnect(mac: &str, connect: bool) -> (bool, String) {
    let target_mac = normalize_mac(mac);
    let mut endpoints: Vec<BluetoothAudioEndpoint> = enumerate_bt_audio_endpoints()
        .into_iter()
        .filter(|ep| ep.mac == target_mac)
        .collect();
    if endpoints.is_empty() {
        return (false, "No Bluetooth audio endpoint found".to_string());
    }
    endpoints.sort_by_key(|e| {
        let low = e.adapter_device_id.to_ascii_lowercase();
        if low.contains("0000110b") || low.contains("a2dp") {
            0
        } else {
            1
        }
    });

    let _com = ComGuard::init_mta();
    let Ok(enumerator): Result<IMMDeviceEnumerator, _> =
        (unsafe { CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL) })
    else {
        return (false, "CoCreateInstance(MMDeviceEnumerator) failed".to_string());
    };

    let prop_id = if connect {
        KSPROPERTY_ONESHOT_RECONNECT
    } else {
        KSPROPERTY_ONESHOT_DISCONNECT
    };
    let mut ks_prop = KSIDENTIFIER {
        Anonymous: KSIDENTIFIER_0 {
            Anonymous: KSIDENTIFIER_0_0 {
                Set: KSPROPSETID_BTAUDIO,
                Id: prop_id,
                Flags: KSPROPERTY_TYPE_GET,
            },
        },
    };

    let mut seen_adapters = HashSet::new();
    let mut succeeded = 0u32;

    for ep in endpoints {
        if !seen_adapters.insert(ep.adapter_device_id.clone()) {
            continue;
        }
        let wide_id = to_wide_null(&ep.adapter_device_id);
        let Ok(adapter_dev) = (unsafe { enumerator.GetDevice(PCWSTR(wide_id.as_ptr())) }) else {
            continue;
        };
        let Ok(ks_ctrl) = (unsafe { adapter_dev.Activate::<IKsControl>(CLSCTX_ALL, None) }) else {
            continue;
        };
        let mut bytes_returned = 0u32;
        let res = unsafe {
            ks_ctrl.KsProperty(
                &mut ks_prop,
                std::mem::size_of::<KSIDENTIFIER>() as u32,
                std::ptr::null_mut(),
                0,
                &mut bytes_returned,
            )
        };
        if res.is_ok() {
            succeeded += 1;
        }
    }

    if succeeded > 0 {
        let action = if connect { "connected" } else { "disconnected" };
        (true, format!("KS audio {} ({} endpoint(s))", action, succeeded))
    } else {
        (false, "KS property request rejected by audio driver".to_string())
    }
}

/// Switch Windows default playback endpoint via undocumented IPolicyConfig::SetDefaultEndpoint (vtable slot 13).
pub fn set_default_audio_endpoint(endpoint_id: &str) -> bool {
    if endpoint_id.is_empty() {
        return false;
    }
    let _com = ComGuard::init_mta();
    let wide_id = to_wide_null(endpoint_id);
    unsafe {
        let mut raw_ptr: *mut c_void = std::ptr::null_mut();
        let hr = windows::Win32::System::Com::CoCreateInstance(
            &CLSID_POLICY_CONFIG_CLIENT,
            None,
            CLSCTX_ALL,
        )
        .map(|u: windows::core::IUnknown| {
            let qhr = (windows::core::Interface::vtable(&u).QueryInterface)(
                windows::core::Interface::as_raw(&u),
                &IID_IPOLICY_CONFIG,
                &mut raw_ptr,
            );
            qhr
        });
        if !matches!(hr, Ok(h) if h.is_ok()) || raw_ptr.is_null() {
            return false;
        }

        // VTable layout: IUnknown (0..2), ..., SetDefaultEndpoint at index 13
        let vtable = *(raw_ptr as *const *const *const c_void);
        let set_default: extern "system" fn(*mut c_void, *const u16, u32) -> HRESULT =
            std::mem::transmute(*vtable.add(13));
        let release: extern "system" fn(*mut c_void) -> u32 =
            std::mem::transmute(*vtable.add(2));

        let mut ok = false;
        for role in 0u32..=2u32 {
            if set_default(raw_ptr, wide_id.as_ptr(), role).is_ok() {
                ok = true;
            }
        }
        release(raw_ptr);
        ok
    }
}

// ---------------------------------------------------------------------------
// Windows 11 DWM Chrome & Taskbar Flyout Positioning
// ---------------------------------------------------------------------------

fn hex_to_colorref(hex: &str) -> u32 {
    let h = hex.trim_start_matches('#');
    if h.len() != 6 {
        return 0x002E2B2B;
    }
    let r = u32::from_str_radix(&h[0..2], 16).unwrap_or(0x2B);
    let g = u32::from_str_radix(&h[2..4], 16).unwrap_or(0x2B);
    let b = u32::from_str_radix(&h[4..6], 16).unwrap_or(0x2E);
    (b << 16) | (g << 8) | r
}

pub fn apply_dwm_window_chrome(hwnd_raw: isize, dark: bool) {
    let hwnd = HWND(hwnd_raw as *mut c_void);
    let dark_val: i32 = if dark { 1 } else { 0 };
    let corner: i32 = DWMWCP_ROUND.0;
    let border_col: u32 = hex_to_colorref(if dark { "#2B2B2E" } else { "#D8D8DC" });
    unsafe {
        // Remove Win32 thick/caption frame styles that cause a bright white border on frameless WebView2 windows
        let cur_style = GetWindowLongW(hwnd, GWL_STYLE) as u32;
        let clean_style =
            cur_style & !(WS_THICKFRAME.0 | WS_CAPTION.0 | WS_BORDER.0 | WS_DLGFRAME.0);
        if clean_style != cur_style {
            SetWindowLongW(hwnd, GWL_STYLE, clean_style as i32);
            let _ = SetWindowPos(
                hwnd,
                HWND::default(),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            );
        }

        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            &dark_val as *const _ as *const c_void,
            std::mem::size_of::<i32>() as u32,
        );
        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_WINDOW_CORNER_PREFERENCE,
            &corner as *const _ as *const c_void,
            std::mem::size_of::<i32>() as u32,
        );
        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_BORDER_COLOR,
            &border_col as *const _ as *const c_void,
            std::mem::size_of::<u32>() as u32,
        );
    }
}

/// Compute physical (x, y) coordinates above the Windows taskbar near the tray / cursor monitor.
pub fn compute_flyout_position(phys_width: i32, phys_height: i32, margin: i32) -> (i32, i32) {
    unsafe {
        let mut pt = POINT::default();
        let _ = GetCursorPos(&mut pt);
        let hmon = MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST);
        let mut mi = MONITORINFO {
            cbSize: std::mem::size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        if GetMonitorInfoW(hmon, &mut mi).as_bool() {
            let work = mi.rcWork;
            let x = (work.right - phys_width - margin).max(work.left + margin);
            let y = (work.bottom - phys_height - margin).max(work.top + margin);
            return (x, y);
        }
    }
    (100, 100)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_extract_mac_ignores_bluetooth_base_uuid() {
        let pnp_id = r"{2}.\\?\bthenum#{0000110b-0000-1000-8000-00805f9b34fb}_vid&0001027d_pid&410a#7&90018ee&0&aabbccddeeff_c00000000#{6994ad04-93ef-11d0-a3cc-00a0c9223196}\src";
        assert_eq!(extract_mac_from_id(pnp_id).as_deref(), Some("AABBCCDDEEFF"));
        assert_eq!(
            extract_mac_from_id("BTHLE\\DEV_112233445566\\7&1BE567B1&0&112233445566").as_deref(),
            Some("112233445566")
        );
        assert_eq!(extract_mac_from_id("{0000110b-0000-1000-8000-00805f9b34fb}"), None);
    }

    #[test]
    fn test_win32_native_queries_run_cleanly() {
        let bats = read_pnp_batteries();
        for (mac, entry) in &bats {
            assert_eq!(mac.len(), 12);
            assert!(entry.battery <= 100);
        }
        let _classic = enum_win32_classic_devices(false);
        let eps = enumerate_bt_audio_endpoints();
        for ep in &eps {
            assert_eq!(ep.mac.len(), 12);
            assert!(!ep.endpoint_id.is_empty());
        }
    }
}
