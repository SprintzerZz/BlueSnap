"""Native Win32 ctypes layer for sub-20ms PnP battery, Classic enumeration, and KS audio connect.

Design references:
- PnP battery via DEVPKEY_Bluetooth_Battery: inspired by BatteryDock / joric/bluetooth-battery-monitor
- Instant Bluetooth Audio connect/disconnect via KSPROPSETID_BtAudio: inspired by ToothTray / BTAudioSysTrayTool
- Classic service toggle fallback via BluetoothAPIs.dll (BluetoothSetServiceState)
"""

from __future__ import annotations

import ctypes
import re
import uuid
from ctypes import POINTER, Structure, byref, c_byte, c_ubyte, c_uint16, c_uint32, c_uint64, c_void_p, c_wchar_p, sizeof
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from bluesnap.models import normalize_mac

# ---------------------------------------------------------------------------
# Common Win32 GUID / DEVPROPKEY definitions
# ---------------------------------------------------------------------------

class GUID(Structure):
    _fields_ = [
        ("Data1", c_uint32),
        ("Data2", c_uint16),
        ("Data3", c_uint16),
        ("Data4", c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "GUID":
        u = uuid.UUID(text)
        d1, d2, d3 = u.fields[0], u.fields[1], u.fields[2]
        tail = u.bytes[8:]
        return cls(d1, d2, d3, (c_ubyte * 8)(*tail))

    def to_str(self) -> str:
        raw = (
            self.Data1.to_bytes(4, "big")
            + self.Data2.to_bytes(2, "big")
            + self.Data3.to_bytes(2, "big")
            + bytes(self.Data4)
        )
        return str(uuid.UUID(bytes=raw)).upper()


class DEVPROPKEY(Structure):
    _fields_ = [
        ("fmtid", GUID),
        ("pid", c_uint32),
    ]


class SP_DEVINFO_DATA(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("ClassGuid", GUID),
        ("DevInst", wintypes.DWORD),
        ("Reserved", ctypes.c_size_t),
    ]


# Device Property Keys
DEVPKEY_Device_FriendlyName = DEVPROPKEY(GUID.from_str("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
DEVPKEY_Device_DeviceDesc = DEVPROPKEY(GUID.from_str("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 2)
DEVPKEY_Device_ContainerId = DEVPROPKEY(GUID.from_str("8C7ED206-3F8A-4827-B3AB-AE9E1FAEFC6C"), 2)
DEVPKEY_Bluetooth_DeviceAddress = DEVPROPKEY(GUID.from_str("2BD67D8B-8BEB-48D5-87E0-6CDA3428040A"), 1)
DEVPKEY_Bluetooth_Battery = DEVPROPKEY(GUID.from_str("104EA319-6EE2-4701-BD47-8DDBF425BBE5"), 2)

DIGCF_PRESENT = 0x00000002
DIGCF_ALLCLASSES = 0x00000004
INVALID_HANDLE_VALUE = c_void_p(-1).value

# SetupAPI bindings
_setupapi = ctypes.windll.setupapi
_setupapi.SetupDiGetClassDevsW.argtypes = [POINTER(GUID), c_wchar_p, wintypes.HWND, wintypes.DWORD]
_setupapi.SetupDiGetClassDevsW.restype = c_void_p
_setupapi.SetupDiEnumDeviceInfo.argtypes = [c_void_p, wintypes.DWORD, POINTER(SP_DEVINFO_DATA)]
_setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
_setupapi.SetupDiGetDevicePropertyW.argtypes = [
    c_void_p,
    POINTER(SP_DEVINFO_DATA),
    POINTER(DEVPROPKEY),
    POINTER(wintypes.DWORD),
    c_void_p,
    wintypes.DWORD,
    POINTER(wintypes.DWORD),
    wintypes.DWORD,
]
_setupapi.SetupDiGetDevicePropertyW.restype = wintypes.BOOL
_setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
    c_void_p,
    POINTER(SP_DEVINFO_DATA),
    c_wchar_p,
    wintypes.DWORD,
    POINTER(wintypes.DWORD),
]
_setupapi.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [c_void_p]
_setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

_MAC_IN_INSTANCE_RE = re.compile(
    r"(?:DEV_|BLUETOOTHDEVICE_|_|&)([0-9A-F]{12})(?:[^0-9A-F]|$)",
    re.IGNORECASE,
)
_IGNORED_12HEX = {"000000000000", "00805F9B34FB", "FFFFFFFFFFFF"}


def extract_mac_from_id(text: str) -> str | None:
    """Extract a 12-hex Bluetooth MAC address from a Windows PnP / audio device ID."""
    if not text:
        return None
    upper = text.upper()
    # Explicit colon/dash MAC first (e.g., AA:BB:CC:DD:EE:FF or aa-bb-cc-dd-ee-ff)
    m_sep = re.search(r"([0-9A-F]{2}[:-]){5}[0-9A-F]{2}", upper)
    if m_sep:
        cand = normalize_mac(m_sep.group(0))
        if cand not in _IGNORED_12HEX:
            return cand
    # Explicit PnP patterns (DEV_XXXXXXXXXXXX, BLUETOOTHDEVICE_XXXXXXXXXXXX, &XXXXXXXXXXXX_)
    matches = _MAC_IN_INSTANCE_RE.findall(upper)
    for cand in reversed(matches):
        if cand not in _IGNORED_12HEX:
            return cand
    return None


def _get_dev_prop_bytes(hdev: c_void_p, dev_info: SP_DEVINFO_DATA, key: DEVPROPKEY) -> tuple[int, bytes] | None:
    prop_type = wintypes.DWORD(0)
    req_size = wintypes.DWORD(0)
    _setupapi.SetupDiGetDevicePropertyW(
        hdev,
        byref(dev_info),
        byref(key),
        byref(prop_type),
        None,
        0,
        byref(req_size),
        0,
    )
    if req_size.value == 0:
        return None
    buf = ctypes.create_string_buffer(req_size.value)
    ok = _setupapi.SetupDiGetDevicePropertyW(
        hdev,
        byref(dev_info),
        byref(key),
        byref(prop_type),
        buf,
        req_size.value,
        byref(req_size),
        0,
    )
    if not ok:
        return None
    return prop_type.value, buf.raw[: req_size.value]


def _get_dev_prop_str(hdev: c_void_p, dev_info: SP_DEVINFO_DATA, key: DEVPROPKEY) -> str:
    res = _get_dev_prop_bytes(hdev, dev_info, key)
    if not res:
        return ""
    _, raw = res
    try:
        return raw.decode("utf-16-le", errors="ignore").rstrip("\x00")
    except Exception:
        return ""


def _get_dev_prop_guid(hdev: c_void_p, dev_info: SP_DEVINFO_DATA, key: DEVPROPKEY) -> str:
    res = _get_dev_prop_bytes(hdev, dev_info, key)
    if not res or len(res[1]) < 16:
        return ""
    g = GUID.from_buffer_copy(res[1][:16])
    return g.to_str()


def _get_instance_id(hdev: c_void_p, dev_info: SP_DEVINFO_DATA) -> str:
    req = wintypes.DWORD(0)
    _setupapi.SetupDiGetDeviceInstanceIdW(hdev, byref(dev_info), None, 0, byref(req))
    if req.value == 0:
        return ""
    buf = ctypes.create_unicode_buffer(req.value)
    if _setupapi.SetupDiGetDeviceInstanceIdW(hdev, byref(dev_info), buf, req.value, byref(req)):
        return buf.value
    return ""


@dataclass(slots=True)
class PnpBatteryEntry:
    mac: str
    battery: int
    friendly_name: str
    instance_id: str
    container_id: str


def read_pnp_batteries() -> dict[str, PnpBatteryEntry]:
    """Read Bluetooth battery percentages from Windows PnP nodes via SetupAPI (<20ms).

    Scans BTHENUM, BTHLE, and BTHLEDEVICE enumerators and maps battery nodes back to
    device MAC addresses using both direct address properties and shared ContainerId.
    """
    container_to_mac: dict[str, str] = {}
    pending_batteries: list[tuple[str | None, str, int, str, str]] = []

    for enumerator in ("BTHENUM", "BTHLE", "BTHLEDEVICE"):
        hdev = _setupapi.SetupDiGetClassDevsW(
            None,
            enumerator,
            None,
            DIGCF_ALLCLASSES | DIGCF_PRESENT,
        )
        if not hdev or hdev == INVALID_HANDLE_VALUE:
            continue
        try:
            idx = 0
            while True:
                dev_info = SP_DEVINFO_DATA()
                dev_info.cbSize = sizeof(SP_DEVINFO_DATA)
                if not _setupapi.SetupDiEnumDeviceInfo(hdev, idx, byref(dev_info)):
                    break
                idx += 1

                inst_id = _get_instance_id(hdev, dev_info)
                container_id = _get_dev_prop_guid(hdev, dev_info, DEVPKEY_Device_ContainerId)

                # Resolve MAC via DEVPKEY_Bluetooth_DeviceAddress or InstanceId
                addr_str = _get_dev_prop_str(hdev, dev_info, DEVPKEY_Bluetooth_DeviceAddress)
                mac = normalize_mac(addr_str) if addr_str and len(normalize_mac(addr_str)) == 12 else None
                if not mac:
                    mac = extract_mac_from_id(inst_id)

                if mac and container_id and container_id != "00000000-0000-0000-0000-000000000000":
                    container_to_mac.setdefault(container_id, mac)

                bat_res = _get_dev_prop_bytes(hdev, dev_info, DEVPKEY_Bluetooth_Battery)
                if bat_res and len(bat_res[1]) >= 1:
                    level = int(bat_res[1][0])
                    if 0 <= level <= 100:
                        name = (
                            _get_dev_prop_str(hdev, dev_info, DEVPKEY_Device_FriendlyName)
                            or _get_dev_prop_str(hdev, dev_info, DEVPKEY_Device_DeviceDesc)
                        )
                        pending_batteries.append((mac, container_id, level, name, inst_id))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hdev)

    results: dict[str, PnpBatteryEntry] = {}
    for mac, container_id, level, name, inst_id in pending_batteries:
        resolved_mac = mac or container_to_mac.get(container_id)
        if not resolved_mac:
            continue
        # Prefer first or non-zero if multiple service nodes report for the same container
        prev = results.get(resolved_mac)
        if prev is None or (prev.battery == 0 and level > 0):
            results[resolved_mac] = PnpBatteryEntry(
                mac=resolved_mac,
                battery=level,
                friendly_name=name,
                instance_id=inst_id,
                container_id=container_id,
            )
    return results


# ---------------------------------------------------------------------------
# Win32 BluetoothAPIs.dll (fast cached Classic enumeration + service toggle)
# ---------------------------------------------------------------------------

class SYSTEMTIME(Structure):
    _fields_ = [
        ("wYear", wintypes.WORD),
        ("wMonth", wintypes.WORD),
        ("wDayOfWeek", wintypes.WORD),
        ("wDay", wintypes.WORD),
        ("wHour", wintypes.WORD),
        ("wMinute", wintypes.WORD),
        ("wSecond", wintypes.WORD),
        ("wMilliseconds", wintypes.WORD),
    ]


class BLUETOOTH_DEVICE_SEARCH_PARAMS(Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("fReturnAuthenticated", wintypes.BOOL),
        ("fReturnRemembered", wintypes.BOOL),
        ("fReturnUnknown", wintypes.BOOL),
        ("fReturnConnected", wintypes.BOOL),
        ("fIssueInquiry", wintypes.BOOL),
        ("cTimeoutMultiplier", c_ubyte),
        ("hRadio", wintypes.HANDLE),
    ]


class BLUETOOTH_DEVICE_INFO(Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("Address", c_uint64),
        ("ulClassofDevice", wintypes.ULONG),
        ("fConnected", wintypes.BOOL),
        ("fRemembered", wintypes.BOOL),
        ("fAuthenticated", wintypes.BOOL),
        ("stLastSeen", SYSTEMTIME),
        ("stLastUsed", SYSTEMTIME),
        ("szName", ctypes.c_wchar * 248),
    ]


class BLUETOOTH_FIND_RADIO_PARAMS(Structure):
    _fields_ = [("dwSize", wintypes.DWORD)]


BLUETOOTH_SERVICE_DISABLE = 0x00
BLUETOOTH_SERVICE_ENABLE = 0x01

GUID_A2DP_SINK = GUID.from_str("0000110B-0000-1000-8000-00805F9B34FB")
GUID_HANDSFREE = GUID.from_str("0000111E-0000-1000-8000-00805F9B34FB")
GUID_AVRCP = GUID.from_str("0000110E-0000-1000-8000-00805F9B34FB")
GUID_HID = GUID.from_str("00001124-0000-1000-8000-00805F9B34FB")

try:
    _bthprops = ctypes.WinDLL("BluetoothAPIs.dll")
    _bthprops.BluetoothFindFirstDevice.argtypes = [
        POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS),
        POINTER(BLUETOOTH_DEVICE_INFO),
    ]
    _bthprops.BluetoothFindFirstDevice.restype = c_void_p
    _bthprops.BluetoothFindNextDevice.argtypes = [c_void_p, POINTER(BLUETOOTH_DEVICE_INFO)]
    _bthprops.BluetoothFindNextDevice.restype = wintypes.BOOL
    _bthprops.BluetoothFindDeviceClose.argtypes = [c_void_p]
    _bthprops.BluetoothFindDeviceClose.restype = wintypes.BOOL
    _bthprops.BluetoothFindFirstRadio.argtypes = [
        POINTER(BLUETOOTH_FIND_RADIO_PARAMS),
        POINTER(wintypes.HANDLE),
    ]
    _bthprops.BluetoothFindFirstRadio.restype = c_void_p
    _bthprops.BluetoothFindRadioClose.argtypes = [c_void_p]
    _bthprops.BluetoothFindRadioClose.restype = wintypes.BOOL
    _bthprops.BluetoothSetServiceState.argtypes = [
        wintypes.HANDLE,
        POINTER(BLUETOOTH_DEVICE_INFO),
        POINTER(GUID),
        wintypes.DWORD,
    ]
    _bthprops.BluetoothSetServiceState.restype = wintypes.DWORD
    _bthprops.BluetoothGetDeviceInfo.argtypes = [wintypes.HANDLE, POINTER(BLUETOOTH_DEVICE_INFO)]
    _bthprops.BluetoothGetDeviceInfo.restype = wintypes.DWORD
except OSError:
    _bthprops = None

_kernel32 = ctypes.windll.kernel32
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


@dataclass(slots=True)
class ClassicDeviceRecord:
    mac: str
    address_int: int
    name: str
    connected: bool
    remembered: bool
    authenticated: bool
    cod: int


def enum_win32_classic_devices(issue_inquiry: bool = False, timeout_multiplier: int = 2) -> list[ClassicDeviceRecord]:
    """Enumerate Bluetooth Classic devices via Win32 BluetoothAPIs.dll.

    With issue_inquiry=False this reads Windows' local cache in <5ms.
    """
    if _bthprops is None:
        return []

    params = BLUETOOTH_DEVICE_SEARCH_PARAMS()
    params.dwSize = sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS)
    params.fReturnAuthenticated = True
    params.fReturnRemembered = True
    params.fReturnConnected = True
    params.fReturnUnknown = bool(issue_inquiry)
    params.fIssueInquiry = bool(issue_inquiry)
    params.cTimeoutMultiplier = max(1, min(48, timeout_multiplier))
    params.hRadio = None

    info = BLUETOOTH_DEVICE_INFO()
    info.dwSize = sizeof(BLUETOOTH_DEVICE_INFO)

    results: list[ClassicDeviceRecord] = []
    hfind = _bthprops.BluetoothFindFirstDevice(byref(params), byref(info))
    if not hfind:
        return results
    try:
        while True:
            mac = normalize_mac(int(info.Address))
            results.append(
                ClassicDeviceRecord(
                    mac=mac,
                    address_int=int(info.Address),
                    name=info.szName or mac,
                    connected=bool(info.fConnected),
                    remembered=bool(info.fRemembered),
                    authenticated=bool(info.fAuthenticated),
                    cod=int(info.ulClassofDevice),
                )
            )
            info = BLUETOOTH_DEVICE_INFO()
            info.dwSize = sizeof(BLUETOOTH_DEVICE_INFO)
            if not _bthprops.BluetoothFindNextDevice(hfind, byref(info)):
                break
    finally:
        _bthprops.BluetoothFindDeviceClose(hfind)
    return results


def toggle_classic_services(mac: str, enable: bool, audio_only: bool = False) -> bool:
    """Fallback Classic connect/disconnect via BluetoothSetServiceState."""
    if _bthprops is None:
        return False

    radio_params = BLUETOOTH_FIND_RADIO_PARAMS(dwSize=sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
    hradio = wintypes.HANDLE()
    hfind = _bthprops.BluetoothFindFirstRadio(byref(radio_params), byref(hradio))
    if not hfind:
        return False

    try:
        dev_info = BLUETOOTH_DEVICE_INFO()
        dev_info.dwSize = sizeof(BLUETOOTH_DEVICE_INFO)
        dev_info.Address = int(normalize_mac(mac), 16)
        _bthprops.BluetoothGetDeviceInfo(hradio, byref(dev_info))

        flag = BLUETOOTH_SERVICE_ENABLE if enable else BLUETOOTH_SERVICE_DISABLE
        guids = [GUID_A2DP_SINK, GUID_HANDSFREE] if audio_only else [GUID_A2DP_SINK, GUID_HANDSFREE, GUID_HID]
        any_ok = False
        for g in guids:
            rc = _bthprops.BluetoothSetServiceState(hradio, byref(dev_info), byref(g), flag)
            if rc == 0:
                any_ok = True
        return any_ok
    finally:
        _kernel32.CloseHandle(hradio)
        _bthprops.BluetoothFindRadioClose(hfind)


# ---------------------------------------------------------------------------
# Windows Core Audio + Kernel Streaming (KSPROPSETID_BtAudio) instant connect
# Reference: ToothTray (m2jean/ToothTray) & BTAudioSysTrayTool
# ---------------------------------------------------------------------------

CLSCTX_ALL = 0x17
COINIT_MULTITHREADED = 0x0
E_ALL = 2  # EDataFlow::eAll
DEVICE_STATE_ACTIVE = 0x00000001
DEVICE_STATE_UNPLUGGED = 0x00000008
DEVICE_STATE_MASK_BT = DEVICE_STATE_ACTIVE | DEVICE_STATE_UNPLUGGED
STGM_READ = 0x00000000

CLSID_MMDeviceEnumerator = GUID.from_str("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID.from_str("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IDeviceTopology = GUID.from_str("2A07407E-6497-4A18-9787-32F79BD0D98F")
IID_IKsControl = GUID.from_str("28F54685-06FD-11D2-B27A-00A0C9223196")

KSPROPSETID_BtAudio = GUID.from_str("7FA06C40-B8F6-4C7E-8556-E8C33A12E54D")
KSPROPERTY_ONESHOT_RECONNECT = 0
KSPROPERTY_ONESHOT_DISCONNECT = 1
KSPROPERTY_TYPE_GET = 0x00000001

# PolicyConfig undocumented COM interface to switch default playback endpoint
CLSID_PolicyConfigClient = GUID.from_str("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
IID_IPolicyConfig = GUID.from_str("F8679F50-850A-41CF-9C72-430F290290C8")


class KSPROPERTY(Structure):
    _fields_ = [
        ("Set", GUID),
        ("Id", c_uint32),
        ("Flags", c_uint32),
    ]


_ole32 = ctypes.windll.ole32
_ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
_ole32.CoInitializeEx.restype = ctypes.c_long
_ole32.CoUninitialize.argtypes = []
_ole32.CoUninitialize.restype = None
_ole32.CoCreateInstance.argtypes = [
    POINTER(GUID),
    c_void_p,
    wintypes.DWORD,
    POINTER(GUID),
    POINTER(c_void_p),
]
_ole32.CoCreateInstance.restype = ctypes.c_long
_ole32.CoTaskMemFree.argtypes = [c_void_p]
_ole32.CoTaskMemFree.restype = None


def _vtable_func(com_ptr: c_void_p, index: int, restype: Any, *argtypes: Any):
    vtable_ptr = ctypes.cast(com_ptr, POINTER(POINTER(c_void_p))).contents
    func_addr = vtable_ptr[index]
    proto = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
    return proto(func_addr)


def _release(com_ptr: c_void_p | None) -> None:
    if com_ptr and com_ptr.value:
        try:
            _vtable_func(com_ptr, 2, c_uint32)(com_ptr)
        except Exception:
            pass


def _read_cotask_wstr(ptr: c_void_p) -> str:
    if not ptr or not ptr.value:
        return ""
    try:
        return ctypes.wstring_at(ptr.value)
    finally:
        _ole32.CoTaskMemFree(ptr)


@dataclass(slots=True)
class BluetoothAudioEndpoint:
    mac: str
    endpoint_id: str
    adapter_device_id: str
    is_active: bool


def enumerate_bt_audio_endpoints() -> list[BluetoothAudioEndpoint]:
    """Enumerate Windows Core Audio endpoints backed by Bluetooth audio drivers."""
    hr_init = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    need_uninit = hr_init in (0, 1)  # S_OK or S_FALSE
    enumerator = c_void_p()
    endpoints: list[BluetoothAudioEndpoint] = []
    try:
        hr = _ole32.CoCreateInstance(
            byref(CLSID_MMDeviceEnumerator),
            None,
            CLSCTX_ALL,
            byref(IID_IMMDeviceEnumerator),
            byref(enumerator),
        )
        if hr != 0 or not enumerator.value:
            return endpoints

        collection = c_void_p()
        hr = _vtable_func(
            enumerator, 3, ctypes.c_long, c_uint32, wintypes.DWORD, POINTER(c_void_p)
        )(enumerator, E_ALL, DEVICE_STATE_MASK_BT, byref(collection))
        if hr != 0 or not collection.value:
            return endpoints

        try:
            count = c_uint32(0)
            _vtable_func(collection, 3, ctypes.c_long, POINTER(c_uint32))(collection, byref(count))
            for i in range(count.value):
                device = c_void_p()
                hr = _vtable_func(collection, 4, ctypes.c_long, c_uint32, POINTER(c_void_p))(
                    collection, i, byref(device)
                )
                if hr != 0 or not device.value:
                    continue
                try:
                    state = wintypes.DWORD(0)
                    _vtable_func(device, 6, ctypes.c_long, POINTER(wintypes.DWORD))(device, byref(state))

                    ep_id_ptr = c_void_p()
                    _vtable_func(device, 5, ctypes.c_long, POINTER(c_void_p))(device, byref(ep_id_ptr))
                    ep_id = _read_cotask_wstr(ep_id_ptr)

                    topo = c_void_p()
                    hr_t = _vtable_func(
                        device, 3, ctypes.c_long, POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)
                    )(device, byref(IID_IDeviceTopology), CLSCTX_ALL, None, byref(topo))
                    if hr_t != 0 or not topo.value:
                        continue
                    try:
                        conn = c_void_p()
                        hr_c = _vtable_func(topo, 4, ctypes.c_long, c_uint32, POINTER(c_void_p))(
                            topo, 0, byref(conn)
                        )
                        if hr_c != 0 or not conn.value:
                            continue
                        try:
                            dev_id_ptr = c_void_p()
                            hr_d = _vtable_func(conn, 10, ctypes.c_long, POINTER(c_void_p))(
                                conn, byref(dev_id_ptr)
                            )
                            if hr_d != 0 or not dev_id_ptr.value:
                                continue
                            adapter_id = _read_cotask_wstr(dev_id_ptr)
                            low = adapter_id.lower()
                            if "bth" not in low:
                                continue
                            mac = extract_mac_from_id(adapter_id)
                            if not mac:
                                continue
                            endpoints.append(
                                BluetoothAudioEndpoint(
                                    mac=mac,
                                    endpoint_id=ep_id,
                                    adapter_device_id=adapter_id,
                                    is_active=(state.value == DEVICE_STATE_ACTIVE),
                                )
                            )
                        finally:
                            _release(conn)
                    finally:
                        _release(topo)
                finally:
                    _release(device)
        finally:
            _release(collection)
    finally:
        _release(enumerator)
        if need_uninit:
            _ole32.CoUninitialize()
    return endpoints


def ks_audio_connect_disconnect(mac: str, connect: bool) -> tuple[bool, str]:
    """Send KSPROPERTY_ONESHOT_RECONNECT / DISCONNECT to Bluetooth audio drivers for `mac`.

    This triggers the exact same fast driver-level reconnect/disconnect path as
    Windows Settings and ToothTray, without disabling or breaking Bluetooth services.
    """
    target_mac = normalize_mac(mac)
    endpoints = [ep for ep in enumerate_bt_audio_endpoints() if ep.mac == target_mac]
    if not endpoints:
        return False, "No Bluetooth audio endpoint found"

    # Prioritize A2DP adapter (UUID 0000110B) first when connecting
    endpoints.sort(
        key=lambda e: (
            0 if ("0000110b" in e.adapter_device_id.lower() or "a2dp" in e.adapter_device_id.lower()) else 1
        )
    )

    hr_init = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    need_uninit = hr_init in (0, 1)
    enumerator = c_void_p()
    succeeded = 0
    seen_adapters: set[str] = set()

    try:
        hr = _ole32.CoCreateInstance(
            byref(CLSID_MMDeviceEnumerator),
            None,
            CLSCTX_ALL,
            byref(IID_IMMDeviceEnumerator),
            byref(enumerator),
        )
        if hr != 0 or not enumerator.value:
            return False, f"CoCreateInstance failed: 0x{hr & 0xFFFFFFFF:08X}"

        prop_id = KSPROPERTY_ONESHOT_RECONNECT if connect else KSPROPERTY_ONESHOT_DISCONNECT
        ks_prop = KSPROPERTY(Set=KSPROPSETID_BtAudio, Id=prop_id, Flags=KSPROPERTY_TYPE_GET)

        for ep in endpoints:
            if ep.adapter_device_id in seen_adapters:
                continue
            seen_adapters.add(ep.adapter_device_id)

            adapter_dev = c_void_p()
            hr_g = _vtable_func(enumerator, 5, ctypes.c_long, c_wchar_p, POINTER(c_void_p))(
                enumerator, ep.adapter_device_id, byref(adapter_dev)
            )
            if hr_g != 0 or not adapter_dev.value:
                continue
            try:
                ks_ctrl = c_void_p()
                hr_a = _vtable_func(
                    adapter_dev, 3, ctypes.c_long, POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)
                )(adapter_dev, byref(IID_IKsControl), CLSCTX_ALL, None, byref(ks_ctrl))
                if hr_a != 0 or not ks_ctrl.value:
                    continue
                try:
                    bytes_returned = wintypes.ULONG(0)
                    hr_ks = _vtable_func(
                        ks_ctrl,
                        3,
                        ctypes.c_long,
                        POINTER(KSPROPERTY),
                        wintypes.ULONG,
                        c_void_p,
                        wintypes.ULONG,
                        POINTER(wintypes.ULONG),
                    )(ks_ctrl, byref(ks_prop), sizeof(KSPROPERTY), None, 0, byref(bytes_returned))
                    if hr_ks == 0:
                        succeeded += 1
                finally:
                    _release(ks_ctrl)
            finally:
                _release(adapter_dev)

        if succeeded > 0:
            action = "connected" if connect else "disconnected"
            return True, f"KS audio {action} ({succeeded} driver endpoint(s))"
        return False, "KS property request rejected by audio driver"
    finally:
        _release(enumerator)
        if need_uninit:
            _ole32.CoUninitialize()


def set_default_audio_endpoint(endpoint_id: str) -> bool:
    """Switch Windows default playback endpoint (Console + Multimedia + Communications)."""
    if not endpoint_id:
        return False
    hr_init = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    need_uninit = hr_init in (0, 1)
    policy = c_void_p()
    try:
        hr = _ole32.CoCreateInstance(
            byref(CLSID_PolicyConfigClient),
            None,
            CLSCTX_ALL,
            byref(IID_IPolicyConfig),
            byref(policy),
        )
        if hr != 0 or not policy.value:
            return False
        # IPolicyConfig::SetDefaultEndpoint is at vtable index 13
        set_default = _vtable_func(policy, 13, ctypes.c_long, c_wchar_p, c_uint32)
        ok = False
        for role in (0, 1, 2):  # eConsole, eMultimedia, eCommunications
            if set_default(policy, endpoint_id, role) == 0:
                ok = True
        return ok
    except Exception:
        return False
    finally:
        _release(policy)
        if need_uninit:
            _ole32.CoUninitialize()
