"""Domain models for BlueSnap Bluetooth devices, scans, and battery readings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class DeviceProtocol(str, Enum):
    CLASSIC = "classic"
    BLE = "ble"
    DUAL = "dual"


class DeviceCategory(str, Enum):
    HEADPHONES = "headphones"
    EARBUDS = "earbuds"
    SPEAKER = "speaker"
    MOUSE = "mouse"
    KEYBOARD = "keyboard"
    CONTROLLER = "controller"
    PHONE = "phone"
    WATCH = "watch"
    OTHER = "other"


class ConnectionState(str, Enum):
    CONNECTED = "connected"
    CONNECTING = "connecting"
    DISCONNECTING = "disconnecting"
    DISCONNECTED = "disconnected"


class BatterySource(str, Enum):
    PNP = "PnP"
    GATT = "BLE GATT"
    ADV = "BLE Adv"
    VENDOR_SPP = "厂商协议"
    UNKNOWN = ""


class AncMode(str, Enum):
    UNKNOWN = "unknown"
    OFF = "off"
    ANC = "anc"
    ANC_LIGHT = "anc_light"
    TRANSPARENCY = "transparency"


@dataclass(slots=True)
class BatteryInfo:
    """Multi-protocol battery snapshot for a Bluetooth device."""

    level: int | None = None  # 0..100 overall or primary percentage
    left: int | None = None   # TWS left earbud (0..100)
    right: int | None = None  # TWS right earbud (0..100)
    case: int | None = None   # TWS charging case (0..100)
    is_charging: bool = False
    left_charging: bool = False
    right_charging: bool = False
    case_charging: bool = False
    source: BatterySource = BatterySource.UNKNOWN
    protocol_label: str = ""  # e.g. "Huawei SPP", "Bose BMAP", "Apple BLE", "Sony MDR"
    model_hint: str = ""      # Optional detected exact model name (e.g. "AirPods Pro 2")
    updated_at: datetime = field(default_factory=datetime.now)

    @property
    def primary_level(self) -> int | None:
        if self.level is not None:
            return max(0, min(100, int(self.level)))
        ear_levels = [v for v in (self.left, self.right) if v is not None]
        if ear_levels:
            return min(ear_levels)
        if self.case is not None:
            return max(0, min(100, int(self.case)))
        return None

    @property
    def has_tws_detail(self) -> bool:
        return any(v is not None for v in (self.left, self.right, self.case))

    def format_short(self, case_label: str = "盒") -> str:
        if self.has_tws_detail:
            parts: list[str] = []
            if self.left is not None:
                bolt = "⚡" if self.left_charging else ""
                parts.append(f"L {self.left}%{bolt}")
            if self.right is not None:
                bolt = "⚡" if self.right_charging else ""
                parts.append(f"R {self.right}%{bolt}")
            if self.case is not None:
                bolt = "⚡" if self.case_charging else ""
                parts.append(f"{case_label} {self.case}%{bolt}")
            return " · ".join(parts)
        lvl = self.primary_level
        if lvl is None:
            return ""
        bolt = "⚡" if self.is_charging else ""
        return f"{lvl}%{bolt}"


@dataclass(slots=True)
class BluetoothDeviceInfo:
    """Unified representation of a paired Bluetooth Classic / BLE device."""

    address: str  # Normalized uppercase 12-hex MAC without separators, e.g. "AABBCCDDEEFF"
    name: str
    protocol: DeviceProtocol = DeviceProtocol.CLASSIC
    category: DeviceCategory = DeviceCategory.OTHER
    state: ConnectionState = ConnectionState.DISCONNECTED
    is_paired: bool = True
    is_audio: bool = False
    device_id: str = ""          # WinRT AEP / DeviceInformation ID
    ble_device_id: str = ""      # WinRT BLE DeviceInformation ID if dual-mode
    pnp_instance_id: str = ""    # Win32 PnP Instance ID
    audio_endpoint_id: str = ""  # Core Audio MMDevice ID for instant KS connect
    battery: BatteryInfo | None = None
    vendor_protocol: str = ""    # Matched vendor key (e.g. "huawei", "bose", "sony", "samsung", "apple")
    vendor_label: str = ""       # Display badge (e.g. "Huawei SPP", "Bose BMAP")
    anc_mode: AncMode = AncMode.UNKNOWN
    supports_anc: bool = False
    supported_anc_modes: tuple[AncMode, ...] = (AncMode.ANC, AncMode.TRANSPARENCY, AncMode.OFF)
    rssi: int | None = None
    last_seen: datetime = field(default_factory=datetime.now)

    @property
    def formatted_mac(self) -> str:
        clean = self.address.upper().replace(":", "").replace("-", "")
        if len(clean) == 12:
            return ":".join(clean[i : i + 2] for i in range(0, 12, 2))
        return self.address

    @property
    def is_connected(self) -> bool:
        return self.state == ConnectionState.CONNECTED


@dataclass(slots=True)
class DiscoveredDevice:
    """Live scan candidate from parallel BLE Advertisement + Classic inquiry."""

    address: str
    name: str
    protocol: DeviceProtocol
    rssi: int | None = None
    is_connectable: bool = True
    is_paired: bool = False
    device_id: str = ""
    category: DeviceCategory = DeviceCategory.OTHER
    battery_hint: BatteryInfo | None = None
    manufacturer_id: int | None = None
    last_seen: datetime = field(default_factory=datetime.now)

    @property
    def formatted_mac(self) -> str:
        clean = self.address.upper().replace(":", "").replace("-", "")
        if len(clean) == 12:
            return ":".join(clean[i : i + 2] for i in range(0, 12, 2))
        return self.address

    @property
    def is_unnamed(self) -> bool:
        n = self.name.strip()
        return not n or n.upper() in ("UNKNOWN", "未命名设备") or n.replace(":", "") == self.address


def normalize_mac(raw: str | int) -> str:
    """Convert int Bluetooth address or formatted MAC string to 12-char uppercase hex."""
    if isinstance(raw, int):
        return f"{raw:012X}"
    cleaned = "".join(ch for ch in str(raw).upper() if ch in "0123456789ABCDEF")
    if len(cleaned) >= 12:
        return cleaned[-12:]
    return cleaned


def infer_category(
    name: str,
    is_audio: bool = False,
    cod: int = 0,
    aep_categories: list[str] | None = None,
) -> DeviceCategory:
    """Infer user-friendly device category from AEP Category, Bluetooth CoD, and name."""
    low = name.lower()
    # 1. Explicit earbud naming check (Windows often classifies TWS buds as Audio.Headphone)
    if any(k in low for k in ("buds", "airpods", "pods", "freebuds", "earbud", "tws", "enco", "flipbuds", "linkbuds")):
        return DeviceCategory.EARBUDS

    # 2. Windows native System.Devices.Aep.Category
    for cat in aep_categories or ():
        c = cat.lower()
        if "keyboard" in c:
            return DeviceCategory.KEYBOARD
        if "mouse" in c:
            return DeviceCategory.MOUSE
        if "game" in c or "controller" in c:
            return DeviceCategory.CONTROLLER
        if "speaker" in c:
            return DeviceCategory.SPEAKER
        if "headphone" in c or "headset" in c or "audio" in c:
            return DeviceCategory.HEADPHONES
        if "phone" in c:
            return DeviceCategory.PHONE
        if "watch" in c or "wearable" in c:
            return DeviceCategory.WATCH

    # 3. Check Bluetooth Class of Device (Major Device Class bits 8..12)
    major = (cod >> 8) & 0x1F
    minor = (cod >> 2) & 0x3F
    if major == 0x04:  # Audio/Video
        if minor in (0x01, 0x02, 0x06):
            return DeviceCategory.HEADPHONES
        if minor in (0x05, 0x08, 0x09, 0x0A):
            return DeviceCategory.SPEAKER
    elif major == 0x05:  # Peripheral
        if minor & 0x20:
            return DeviceCategory.MOUSE
        if minor & 0x10:
            return DeviceCategory.KEYBOARD
        if (minor & 0x0F) in (0x01, 0x02):
            return DeviceCategory.CONTROLLER
    elif major == 0x02:
        return DeviceCategory.PHONE
    elif major == 0x07:
        return DeviceCategory.WATCH

    low = name.lower()
    if any(k in low for k in ("buds", "airpods", "pods", "freebuds", "earbud", "tws", "encow", "flipbuds", "linkbuds")):
        return DeviceCategory.EARBUDS
    if any(k in low for k in ("bose", "wh-", "xm3", "xm4", "xm5", "headphone", "headset", "qc", "beats", "marshall", "sennheiser", "jbl tune", "studio", "耳机")):
        return DeviceCategory.HEADPHONES
    if any(k in low for k in ("speaker", "soundlink", "homepod", "jbl flip", "jbl charge", "boombox", "音箱")):
        return DeviceCategory.SPEAKER
    if any(k in low for k in ("mouse", "mx master", "mx anywhere", "g pro", "g304", "g502", "viper", "deathadder", "pebble", "鼠标")):
        return DeviceCategory.MOUSE
    if any(k in low for k in ("keyboard", "keychron", "hhkb", "mx keys", "k380", "nuphy", "机械键盘", "键盘")):
        return DeviceCategory.KEYBOARD
    if any(k in low for k in ("xbox", "dualsense", "dualshock", "pro controller", "gamepad", "8bitdo", "手柄")):
        return DeviceCategory.CONTROLLER
    if any(k in low for k in ("iphone", "galaxy s", "pixel", "xiaomi", "huawei", "phone", "手机")):
        return DeviceCategory.PHONE
    if any(k in low for k in ("watch", "band", "手环", "手表")):
        return DeviceCategory.WATCH
    if is_audio:
        return DeviceCategory.HEADPHONES
    return DeviceCategory.OTHER
