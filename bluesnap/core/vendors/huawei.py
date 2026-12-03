"""Huawei & Honor FreeBuds RFCOMM SPP protocol (OpenFreebuds specification).

Reference: melianmiko/OpenFreebuds
Supports: FreeBuds 3/4/5/6, Pro/Pro 2/Pro 3/Pro 4, 4i/5i/6i, SE/SE 2, Studio, Lipstick, Honor Earbuds.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

SPP_UUID = "00001101-0000-1000-8000-00805f9b34fb"
HUAWEI_CUSTOM_UUID = "0000fd9a-0000-1000-8000-00805f9b34fb"

CMD_BATTERY_GET = b"\x01\x08"
CMD_BATTERY_NOTIFY = b"\x01\x27"
CMD_ANC_GET = b"\x2b\x2a"
CMD_ANC_SET = b"\x2b\x04"
CMD_ANC_NOTIFY = b"\x2b\x03"

HUAWEI_NAME_HINTS = (
    "freebuds",
    "freelace",
    "huawei",
    "honor earbuds",
    "honor choice",
    "flypods",
    "freeclip",
)


def crc16_xmodem(data: bytes) -> int:
    """CRC-16/XMODEM (poly=0x1021, init=0x0000)."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def build_huawei_packet(cmd: bytes, tlvs: list[tuple[int, bytes]] | tuple[tuple[int, bytes], ...] = ()) -> bytes:
    """Encode a Huawei 0x5A RFCOMM frame with CRC16/XMODEM trailer."""
    body = bytearray(b"\x00")
    body.extend(cmd)
    for tag, val in tlvs:
        body.append(tag & 0xFF)
        body.append(len(val) & 0xFF)
        body.extend(val)
    header = bytes([0x5A]) + len(body).to_bytes(2, "big") + bytes(body)
    crc = crc16_xmodem(header).to_bytes(2, "big")
    return header + crc


@dataclass(slots=True)
class HuaweiFrame:
    cmd: bytes
    tlvs: dict[int, bytes]


def parse_huawei_stream(raw: bytes) -> list[HuaweiFrame]:
    """Extract all valid CRC-verified Huawei 0x5A frames from an RFCOMM byte stream."""
    frames: list[HuaweiFrame] = []
    idx = 0
    n = len(raw)
    while idx + 8 <= n:
        if raw[idx] != 0x5A:
            idx += 1
            continue
        length = int.from_bytes(raw[idx + 1 : idx + 3], "big")
        total_len = 3 + length + 2
        if length < 3 or idx + total_len > n:
            idx += 1
            continue
        frame_wo_crc = raw[idx : idx + 3 + length]
        expected_crc = int.from_bytes(raw[idx + 3 + length : idx + total_len], "big")
        if crc16_xmodem(frame_wo_crc) != expected_crc:
            idx += 1
            continue

        # body[0] is fixed 0x00, body[1:3] is 2-byte command ID, body[3:] are TLVs
        body = raw[idx + 3 : idx + 3 + length]
        cmd = body[1:3]
        tlvs: dict[int, bytes] = {}
        pos = 3
        while pos + 2 <= len(body):
            tag = body[pos]
            vlen = body[pos + 1]
            pos += 2
            if pos + vlen > len(body):
                break
            tlvs[tag] = body[pos : pos + vlen]
            pos += vlen

        frames.append(HuaweiFrame(cmd=cmd, tlvs=tlvs))
        idx += total_len
    return frames


def parse_huawei_battery(tlvs: dict[int, bytes]) -> BatteryInfo | None:
    """Decode Huawei 0x01 08 / 0x01 27 battery TLVs."""
    global_lvl: int | None = None
    if 1 in tlvs and len(tlvs[1]) >= 1:
        val = tlvs[1][0]
        if 0 <= val <= 100:
            global_lvl = val

    left = right = case = None
    if 2 in tlvs and len(tlvs[2]) >= 3:
        l_raw, r_raw, c_raw = tlvs[2][0], tlvs[2][1], tlvs[2][2]
        left = l_raw if 0 <= l_raw <= 100 else None
        right = r_raw if 0 <= r_raw <= 100 else None
        case = c_raw if 0 <= c_raw <= 100 else None

    l_chg = r_chg = c_chg = False
    if 3 in tlvs and len(tlvs[3]) >= 3:
        l_chg = bool(tlvs[3][0])
        r_chg = bool(tlvs[3][1])
        c_chg = bool(tlvs[3][2])

    if global_lvl is None and left is None and right is None and case is None:
        return None

    return BatteryInfo(
        level=global_lvl,
        left=left,
        right=right,
        case=case,
        is_charging=l_chg or r_chg,
        left_charging=l_chg,
        right_charging=r_chg,
        case_charging=c_chg,
        source=BatterySource.VENDOR_SPP,
        protocol_label="Huawei SPP",
        updated_at=datetime.now(),
    )


def is_open_fit_huawei(name: str) -> bool:
    """Detect Huawei semi-in-ear models (FreeBuds 3/4/4E/5) that lack hardware Transparency mode."""
    low = name.lower()
    if any(k in low for k in ("pro", "4i", "5i", "6i", "se", "studio", "freelace")):
        return False
    return any(k in low for k in ("freebuds 3", "freebuds 4", "freebuds 5"))


def parse_huawei_anc(tlvs: dict[int, bytes], open_fit: bool = False) -> AncMode:
    """Decode Huawei 0x2B 2A / 0x2B 03 ANC status TLV ([level, mode])."""
    raw = tlvs.get(1)
    if not raw or len(raw) < 2:
        return AncMode.UNKNOWN
    level_byte, mode_byte = raw[0], raw[1]
    if mode_byte == 0:
        return AncMode.OFF
    if mode_byte == 1:
        if open_fit and level_byte == 1:
            return AncMode.ANC_LIGHT
        return AncMode.ANC
    if mode_byte == 2:
        return AncMode.OFF if open_fit else AncMode.TRANSPARENCY
    return AncMode.UNKNOWN


def build_huawei_anc_set(mode: AncMode) -> bytes:
    """Build Huawei 0x2B 04 noise control command ([mode, level]).

    Verified live on HUAWEI FreeBuds 5:
      - [0x01, 0x02]: General / Balanced ANC (triggers 2b2c=0x02 active DSP immediately)
      - [0x01, 0x01]: Cozy / Light ANC
      - [0x02, 0xFF]: Awareness / Transparency (in-ear models: FreeBuds Pro / 4i / 5i / 6i)
      - [0x00, 0x00]: ANC Off
    """
    if mode == AncMode.ANC:
        payload = bytes([0x01, 0x02])
    elif mode == AncMode.ANC_LIGHT:
        payload = bytes([0x01, 0x01])
    elif mode == AncMode.TRANSPARENCY:
        payload = bytes([0x02, 0xFF])
    else:
        payload = bytes([0x00, 0x00])
    return build_huawei_packet(CMD_ANC_SET, [(1, payload)])


class HuaweiFreeBudsProtocol(VendorProtocol):
    key = "huawei"
    label = "Huawei SPP"
    supports_anc = True
    rfcomm_uuids = (SPP_UUID,)

    def __init__(self) -> None:
        self._last_mode: dict[str, AncMode] = {}

    def supported_modes_for(self, device: BluetoothDeviceInfo) -> tuple[AncMode, ...]:
        if is_open_fit_huawei(device.name):
            return (AncMode.ANC, AncMode.ANC_LIGHT, AncMode.OFF)
        return (AncMode.ANC, AncMode.TRANSPARENCY, AncMode.OFF)

    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        low = device.name.lower()
        if any(h in low for h in HUAWEI_NAME_HINTS):
            return SPP_UUID in rfcomm_uuids or not rfcomm_uuids
        # Huawei also advertises custom UUID 0000fd9a alongside SPP
        return HUAWEI_CUSTOM_UUID in rfcomm_uuids and SPP_UUID in rfcomm_uuids

    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        open_fit = is_open_fit_huawei(device.name)
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_huawei_packet(CMD_BATTERY_GET, [(1, b""), (2, b""), (3, b"")]))
                await asyncio.sleep(0.08)
                await sess.send(build_huawei_packet(CMD_ANC_GET, [(1, b"")]))
                raw = await sess.drain(total_timeout=1.1, idle_timeout=0.3)
                if raw:
                    break
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.35)
                    continue
                return None

        frames = parse_huawei_stream(raw)
        battery: BatteryInfo | None = None
        anc = AncMode.UNKNOWN
        for frame in frames:
            if frame.cmd in (CMD_BATTERY_GET, CMD_BATTERY_NOTIFY):
                parsed = parse_huawei_battery(frame.tlvs)
                if parsed is not None:
                    battery = parsed
            elif frame.cmd in (CMD_ANC_GET, CMD_ANC_NOTIFY):
                parsed_anc = parse_huawei_anc(frame.tlvs, open_fit=open_fit)
                if parsed_anc != AncMode.UNKNOWN:
                    anc = parsed_anc

        if battery is None and anc == AncMode.UNKNOWN:
            return None
        if anc != AncMode.UNKNOWN:
            self._last_mode[device.address] = anc

        return VendorTelemetry(
            vendor_key=self.key,
            vendor_label=self.label,
            battery=battery,
            anc_mode=anc,
            supports_anc=True,
            supported_anc_modes=self.supported_modes_for(device),
        )

    async def set_anc_mode(
        self,
        device: BluetoothDeviceInfo,
        mode: AncMode,
        pool: RfcommPool,
    ) -> tuple[bool, str]:
        open_fit = is_open_fit_huawei(device.name)
        if open_fit and mode == AncMode.TRANSPARENCY:
            return False, "半入耳式耳机硬件不支持通透模式"

        last_exc: Exception | None = None
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                # Flush any stale unsolicited notifications before issuing write
                await sess.drain(total_timeout=0.12, idle_timeout=0.06)

                # When entering ANC from OFF/unknown, send [0x01, 0xFF] first so Huawei firmware
                # plays the ANC-enabled prompt chime, then set the exact target level.
                prev_hw_mode = self._last_mode.get(device.address, AncMode.UNKNOWN)
                if mode in (AncMode.ANC, AncMode.ANC_LIGHT) and prev_hw_mode not in (
                    AncMode.ANC,
                    AncMode.ANC_LIGHT,
                ):
                    await sess.send(build_huawei_packet(CMD_ANC_SET, [(1, bytes([0x01, 0xFF]))]))
                    await asyncio.sleep(0.14)

                await sess.send(build_huawei_anc_set(mode))
                await asyncio.sleep(0.18)
                await sess.send(build_huawei_packet(CMD_ANC_GET, [(1, b"")]))
                raw = await sess.drain(total_timeout=0.85, idle_timeout=0.25)
                last_exc = None
                break
            except Exception as exc:
                pool.drop(device.address)
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.45)
                    continue

        if last_exc is not None:
            return False, f"华为协议切换失败: {last_exc}"

        frames = parse_huawei_stream(raw)
        ack_ok = any(f.cmd == CMD_ANC_SET for f in frames)
        actual = AncMode.UNKNOWN
        for f in frames:
            if f.cmd in (CMD_ANC_GET, CMD_ANC_NOTIFY):
                val = parse_huawei_anc(f.tlvs, open_fit=open_fit)
                if val != AncMode.UNKNOWN:
                    actual = val

        label_map = {
            AncMode.ANC: "均衡降噪" if open_fit else "降噪模式",
            AncMode.ANC_LIGHT: "轻度降噪",
            AncMode.TRANSPARENCY: "通透模式",
            AncMode.OFF: "关闭降噪",
        }
        if actual != AncMode.UNKNOWN:
            self._last_mode[device.address] = actual
        if actual == mode or (ack_ok and actual == AncMode.UNKNOWN):
            self._last_mode[device.address] = mode
            return True, f"已切换至{label_map.get(mode, mode.value)}"
        if actual != AncMode.UNKNOWN:
            return False, "耳机未切换（请确认双耳已正确佩戴）"
        return True, f"已发送{label_map.get(mode, mode.value)}指令"
