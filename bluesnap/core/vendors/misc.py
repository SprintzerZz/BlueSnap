"""Additional mainstream vendor protocols: Anker Soundcore (RFCOMM), Google Fast Pair (BLE 0xFE2C), Xiaomi (BLE 0x038F)."""

from __future__ import annotations

import asyncio
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

# ---------------------------------------------------------------------------
# 1. Google Fast Pair BLE Service Data (UUID 0xFE2C)
# Covers: Google Pixel Buds, Nothing Ear, OnePlus Buds, JBL, Beats, Sony Fast Pair devices
# ---------------------------------------------------------------------------

FAST_PAIR_SERVICE_UUID = 0xFE2C


def parse_google_fast_pair_service_data(data: bytes) -> BatteryInfo | None:
    """Parse Google Fast Pair Account Key Filter battery extension (0xFE2C).

    Spec: After header byte and Account Key Filter field, optional Battery section has:
      type_len byte: high nibble = length (3 for L/R/Case), low nibble = 0x3 (show UI) or 0x4 (hide UI)
      followed by 3 bytes: [Left, Right, Case] where bit7 = charging, bits0..6 = 0..100 (127 = unknown).
    """
    if len(data) < 5:
        return None

    # Walk TLV-like fields starting after byte 0 (flags/version) when bit 4..7 == 0 (not discoverable model ID)
    # In non-discoverable Fast Pair advertisements: byte[0] = 0x00 (or flags)
    idx = 1
    n = len(data)
    while idx < n:
        header = data[idx]
        field_len = (header >> 4) & 0x0F
        field_type = header & 0x0F
        idx += 1
        if idx + field_len > n:
            break
        if field_type in (0x03, 0x04) and field_len >= 3:
            b_l, b_r, b_c = data[idx], data[idx + 1], data[idx + 2]

            def _dec(raw_b: int) -> tuple[int | None, bool]:
                chg = bool(raw_b & 0x80)
                val = raw_b & 0x7F
                return (val if 0 <= val <= 100 else None), chg

            left, l_chg = _dec(b_l)
            right, r_chg = _dec(b_r)
            case, c_chg = _dec(b_c)
            if any(v is not None for v in (left, right, case)):
                return BatteryInfo(
                    left=left,
                    right=right,
                    case=case,
                    is_charging=l_chg or r_chg,
                    left_charging=l_chg,
                    right_charging=r_chg,
                    case_charging=c_chg,
                    source=BatterySource.ADV,
                    protocol_label="Fast Pair",
                    updated_at=datetime.now(),
                )
        idx += field_len
    return None


# ---------------------------------------------------------------------------
# 2. Xiaomi / Redmi / Poco Buds BLE Manufacturer Data (Company ID 0x038F)
# ---------------------------------------------------------------------------

XIAOMI_COMPANY_ID = 0x038F


def parse_xiaomi_ble_battery(company_id: int, data: bytes) -> BatteryInfo | None:
    """Parse Xiaomi Fast Connect BLE advertisement battery bytes (company 0x038F)."""
    if company_id != XIAOMI_COMPANY_ID or len(data) < 12:
        return None
    # Xiaomi headset broadcast signature commonly contains 0x01 0x02 or 0x21 prefix with L/R/Case bytes
    # Safe heuristic: check strict marker + valid 0..100 / 0xFF ranges
    if data[0] == 0x01 and data[1] == 0x02 and len(data) >= 14:
        raw_l, raw_r, raw_c = data[10], data[11], data[12]

        def _dec(v: int) -> tuple[int | None, bool]:
            if v == 0xFF or (v & 0x7F) > 100:
                return None, False
            return v & 0x7F, bool(v & 0x80)

        left, l_chg = _dec(raw_l)
        right, r_chg = _dec(raw_r)
        case, c_chg = _dec(raw_c)
        if any(x is not None for x in (left, right, case)):
            return BatteryInfo(
                left=left,
                right=right,
                case=case,
                is_charging=l_chg or r_chg,
                left_charging=l_chg,
                right_charging=r_chg,
                case_charging=c_chg,
                source=BatterySource.ADV,
                protocol_label="Xiaomi BLE",
                updated_at=datetime.now(),
            )
    return None


# ---------------------------------------------------------------------------
# 3. Anker Soundcore RFCOMM Protocol (OpenSCQ30 specification)
# Supports: Life Q30/Q35/Q45, Space One/Q45, Liberty 3/4/4 NC, Life P3, AeroFit
# ---------------------------------------------------------------------------

SOUNDCORE_UUIDS = (
    "011cf5da-0000-1000-8000-00805f9b34fb",
    "0cf12d31-fac3-4553-bd80-d6832e7b32be",
    "00001101-0000-1000-8000-00805f9b34fb",
)
SOUNDCORE_NAME_HINTS = ("soundcore", "anker", "liberty ", "life q3", "life q4", "life p3", "space one", "space a40")


def build_soundcore_packet(cmd_group: int, cmd_id: int, payload: bytes = b"") -> bytes:
    """Encode Anker Soundcore 0x08 0xEE RFCOMM packet with 8-bit sum checksum."""
    # Total length includes header (5) + cmd (2) + len (2) + payload + checksum (1)
    total_len = 5 + 2 + 2 + len(payload) + 1
    body = bytes([0x08, 0xEE, 0x00, 0x00, 0x00, cmd_group & 0xFF, cmd_id & 0xFF])
    body += total_len.to_bytes(2, "little") + payload
    checksum = sum(body) & 0xFF
    return body + bytes([checksum])


def parse_soundcore_state(raw: bytes) -> tuple[BatteryInfo | None, AncMode]:
    """Parse Anker Soundcore state update packet (0x09 0xFF ... 0x01 0x01)."""
    idx = raw.find(b"\x09\xff\x00\x00\x01")
    if idx == -1 or idx + 12 > len(raw):
        return None, AncMode.UNKNOWN
    pkt = raw[idx:]
    cmd_group, cmd_id = pkt[5], pkt[6]
    if cmd_group != 0x01 or cmd_id != 0x01:
        return None, AncMode.UNKNOWN

    # Payload starts at index 9
    # Over-ear models (Q30/Q35): payload[0]=battery (0..5 scale -> *20%), payload[1]=charging
    # TWS models (Liberty/P3): payload[2]=left(0..5), payload[3]=right(0..5), payload[4]=chg_l, payload[5]=chg_r
    p = pkt[9:-1]
    if len(p) < 4:
        return None, AncMode.UNKNOWN

    battery: BatteryInfo | None = None
    if 0 <= p[0] <= 5:
        lvl = min(100, p[0] * 20)
        battery = BatteryInfo(
            level=lvl,
            is_charging=bool(p[1]) if len(p) > 1 else False,
            source=BatterySource.VENDOR_SPP,
            protocol_label="Soundcore",
            updated_at=datetime.now(),
        )
    elif 0 <= p[0] <= 100:
        battery = BatteryInfo(
            level=p[0],
            source=BatterySource.VENDOR_SPP,
            protocol_label="Soundcore",
            updated_at=datetime.now(),
        )
    return battery, AncMode.UNKNOWN


class AnkerSoundcoreProtocol(VendorProtocol):
    key = "soundcore"
    label = "Soundcore SPP"
    supports_anc = True
    rfcomm_uuids = SOUNDCORE_UUIDS

    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        if any(u in rfcomm_uuids for u in SOUNDCORE_UUIDS[:2]):
            return True
        low = device.name.lower()
        return any(h in low for h in SOUNDCORE_NAME_HINTS)

    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_soundcore_packet(0x01, 0x01))
                raw = await sess.drain(total_timeout=1.1, idle_timeout=0.3)
                if raw:
                    break
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue
                return None

        battery, anc = parse_soundcore_state(raw)
        if battery is None and anc == AncMode.UNKNOWN:
            return None
        return VendorTelemetry(
            vendor_key=self.key,
            vendor_label=self.label,
            battery=battery,
            anc_mode=anc,
            supports_anc=True,
        )

    async def set_anc_mode(
        self,
        device: BluetoothDeviceInfo,
        mode: AncMode,
        pool: RfcommPool,
    ) -> tuple[bool, str]:
        mode_val = {AncMode.ANC: 0x00, AncMode.TRANSPARENCY: 0x01, AncMode.OFF: 0x02}.get(mode, 0x02)
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_soundcore_packet(0x06, 0x81, bytes([mode_val, 0x00, 0x00, 0x00])))
                await sess.drain(total_timeout=0.5, idle_timeout=0.2)
                last_exc = None
                break
            except Exception as exc:
                pool.drop(device.address)
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.45)
                    continue

        if last_exc is not None:
            return False, f"Soundcore 切换失败: {last_exc}"
        label_map = {AncMode.ANC: "降噪模式", AncMode.TRANSPARENCY: "通透模式", AncMode.OFF: "正常模式"}
        return True, f"Soundcore 已切换至{label_map.get(mode, mode.value)}"
