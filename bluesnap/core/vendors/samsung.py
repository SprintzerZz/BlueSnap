"""Samsung Galaxy Buds RFCOMM SPP protocol (GalaxyBudsClient specification).

Reference: timschneeb/GalaxyBudsClient
Supports: Galaxy Buds, Buds+, Buds Live, Buds Pro, Buds2, Buds2 Pro, Buds FE, Buds3, Buds3 Pro.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

GALAXY_BUDS_UUIDS = (
    "2e73a4ad-332d-41fc-90e2-16bef06523f2",  # Buds2 / Buds2 Pro / Buds FE / Buds3
    "a23d00bc-217c-123b-9c00-fc44577136ee",  # Buds Pro
    "00001102-0000-1000-8000-00805f9b34fd",  # Buds+ / Buds Live
    "00001101-0000-1000-8000-00805f9b34fb",  # Legacy Galaxy Buds SPP
)
GALAXY_NAME_HINTS = ("galaxy buds", "buds+", "buds live", "buds pro", "buds2", "buds3", "buds fe")

SOF_MODERN = 0xFD
EOF_MODERN = 0xDD
SOF_LEGACY = 0xFE
EOF_LEGACY = 0xDC

MSG_STATUS_UPDATED = 0x60
MSG_EXTENDED_STATUS_UPDATED = 0x61
MSG_SET_NOISE_CONTROLS = 0x78


def crc16_ccitt_samsung(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


def build_galaxy_buds_packet(msg_id: int, payload: bytes = b"", legacy: bool = False) -> bytes:
    """Encode a Galaxy Buds RFCOMM frame (modern 0xFD..0xDD or legacy 0xFE..0xDC)."""
    body = bytes([msg_id & 0xFF]) + payload
    crc = crc16_ccitt_samsung(body).to_bytes(2, "little")
    frame_size = len(body) + len(crc)
    header = frame_size & 0x03FF  # Request flag bit 12 = 0
    sof = SOF_LEGACY if legacy else SOF_MODERN
    eof = EOF_LEGACY if legacy else EOF_MODERN
    return bytes([sof]) + header.to_bytes(2, "little") + body + crc + bytes([eof])


@dataclass(slots=True)
class GalaxyBudsFrame:
    msg_id: int
    payload: bytes


def parse_galaxy_buds_stream(raw: bytes) -> list[GalaxyBudsFrame]:
    """Decode Galaxy Buds frames from an RFCOMM byte stream."""
    frames: list[GalaxyBudsFrame] = []
    idx = 0
    n = len(raw)
    while idx + 6 <= n:
        sof = raw[idx]
        if sof not in (SOF_MODERN, SOF_LEGACY):
            idx += 1
            continue
        expected_eof = EOF_LEGACY if sof == SOF_LEGACY else EOF_MODERN
        header = int.from_bytes(raw[idx + 1 : idx + 3], "little")
        size = header & 0x03FF  # includes msg_id + payload + 2-byte CRC
        total_len = 1 + 2 + size + 1
        if size < 3 or idx + total_len > n or raw[idx + total_len - 1] != expected_eof:
            idx += 1
            continue

        body_with_crc = raw[idx + 3 : idx + 3 + size]
        body = body_with_crc[:-2]
        # Accept valid CRC (some models store big-endian or little-endian CRC)
        crc_le = int.from_bytes(body_with_crc[-2:], "little")
        crc_be = int.from_bytes(body_with_crc[-2:], "big")
        calc = crc16_ccitt_samsung(body)
        if calc not in (crc_le, crc_be):
            idx += 1
            continue

        frames.append(GalaxyBudsFrame(msg_id=body[0], payload=body[1:]))
        idx += total_len
    return frames


def parse_galaxy_buds_status(frames: list[GalaxyBudsFrame]) -> tuple[BatteryInfo | None, AncMode]:
    """Parse STATUS_UPDATED (0x60) / EXTENDED_STATUS_UPDATED (0x61) telemetry."""
    battery: BatteryInfo | None = None
    anc = AncMode.UNKNOWN

    for f in frames:
        p = f.payload
        if f.msg_id == MSG_EXTENDED_STATUS_UPDATED and len(p) >= 8:
            # Revision(0), EarType(1), BatL(2), BatR(3), Coupled(4), MainConn(5), Placement(6), BatCase(7)
            left = p[2] if 0 <= p[2] <= 100 else None
            right = p[3] if 0 <= p[3] <= 100 else None
            case = p[7] if 0 <= p[7] <= 100 else None
            if any(v is not None for v in (left, right, case)):
                battery = BatteryInfo(
                    left=left,
                    right=right,
                    case=case,
                    source=BatterySource.VENDOR_SPP,
                    protocol_label="Galaxy Buds",
                    updated_at=datetime.now(),
                )
            # Noise controls field on Buds Pro / Buds2 / Buds2 Pro / FE / Buds3 (typically byte 24 or 12)
            if len(p) >= 9:
                ambient_en = p[8]
                if ambient_en == 1:
                    anc = AncMode.TRANSPARENCY
            if len(p) >= 25:
                nc = p[24]
                if nc == 0:
                    anc = AncMode.OFF
                elif nc == 1:
                    anc = AncMode.ANC
                elif nc == 2:
                    anc = AncMode.TRANSPARENCY
        elif f.msg_id == MSG_STATUS_UPDATED and len(p) >= 6:
            # Revision(0), BatL(1), BatR(2), Coupled(3), MainConn(4), Placement(5), [BatCase(6)]
            left = p[1] if 0 <= p[1] <= 100 else None
            right = p[2] if 0 <= p[2] <= 100 else None
            case = p[6] if (len(p) >= 7 and 0 <= p[6] <= 100) else None
            if any(v is not None for v in (left, right, case)):
                battery = BatteryInfo(
                    left=left,
                    right=right,
                    case=case,
                    source=BatterySource.VENDOR_SPP,
                    protocol_label="Galaxy Buds",
                    updated_at=datetime.now(),
                )

    return battery, anc


class SamsungGalaxyBudsProtocol(VendorProtocol):
    key = "samsung"
    label = "Galaxy Buds"
    supports_anc = True
    rfcomm_uuids = GALAXY_BUDS_UUIDS

    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        if any(u in rfcomm_uuids for u in GALAXY_BUDS_UUIDS[:3]):
            return True
        low = device.name.lower()
        return any(h in low for h in GALAXY_NAME_HINTS)

    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        frames: list[GalaxyBudsFrame] = []
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                raw = await sess.drain(total_timeout=1.4, idle_timeout=0.4)
                frames = parse_galaxy_buds_stream(raw)
                for f in frames:
                    if f.msg_id in (MSG_STATUS_UPDATED, MSG_EXTENDED_STATUS_UPDATED):
                        await sess.send(build_galaxy_buds_packet(f.msg_id, b"\x00"))
                        break
                if frames:
                    break
                # Re-open on idle poll if buds only push status upon connect
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue
                return None

        battery, anc = parse_galaxy_buds_status(frames)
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
        mode_byte = {AncMode.OFF: 0x00, AncMode.ANC: 0x01, AncMode.TRANSPARENCY: 0x02}.get(mode, 0x00)
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_galaxy_buds_packet(MSG_SET_NOISE_CONTROLS, bytes([mode_byte])))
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
            return False, f"Galaxy Buds 切换失败: {last_exc}"
        label_map = {AncMode.ANC: "主动降噪", AncMode.TRANSPARENCY: "环境音模式", AncMode.OFF: "关闭降噪"}
        return True, f"Galaxy Buds 已切换至{label_map.get(mode, mode.value)}"
