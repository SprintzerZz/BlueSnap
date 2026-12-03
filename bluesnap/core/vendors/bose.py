"""Bose BMAP (Bose Management and Audio Protocol) over RFCOMM.

References: Denton-L/based-connect, aaronsb/bosectl, MadEyez/quietrebellion.
Supports: QuietComfort 35/35 II/45/SE/Ultra, NC700, QC Earbuds, SoundSport, SoundLink.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

BOSE_BMAP_UUID = "00000000-deca-fade-deca-deafdecacaff"
BOSE_NAME_HINTS = ("bose", "qc35", "qc45", "qc ultra", "quietcomfort", "nc700", "soundlink", "soundsport")

# BMAP Function Blocks
BLK_PRODUCT_INFO = 0x00
BLK_SETTINGS = 0x01
BLK_STATUS = 0x02

# BMAP Operators
OP_SET = 0x00
OP_GET = 0x01
OP_SETGET = 0x02
OP_STATUS = 0x03
OP_ERROR = 0x04
OP_START = 0x05
OP_RESULT = 0x06

# Key Function IDs
FN_INIT = 0x01         # Block 0x00: BMAP handshake
FN_BATTERY = 0x02      # Block 0x02: Battery level (1 byte 0..100)
FN_ANR_LEGACY = 0x06   # Block 0x01: QC35 II ANC level (0x00=off, 0x01=high, 0x03=low)
FN_CNC_MODERN = 0x05   # Block 0x01: NC700 / QC45 / QC Ultra CNC level (0..10, 0=max ANC, 10=aware)


def build_bmap_packet(block: int, func: int, op: int, payload: bytes = b"") -> bytes:
    return bytes([block & 0xFF, func & 0xFF, op & 0xFF, len(payload) & 0xFF]) + payload


@dataclass(slots=True)
class BmapFrame:
    block: int
    func: int
    op: int
    payload: bytes


def parse_bmap_stream(raw: bytes) -> list[BmapFrame]:
    """Slice contiguous BMAP frames [block, func, op, length, payload...]."""
    frames: list[BmapFrame] = []
    idx = 0
    n = len(raw)
    while idx + 4 <= n:
        block, func, op, plen = raw[idx], raw[idx + 1], raw[idx + 2], raw[idx + 3]
        if op > 0x07 or idx + 4 + plen > n:
            idx += 1
            continue
        payload = raw[idx + 4 : idx + 4 + plen]
        frames.append(BmapFrame(block=block, func=func, op=op, payload=payload))
        idx += 4 + plen
    return frames


def parse_bose_telemetry(frames: list[BmapFrame]) -> tuple[BatteryInfo | None, AncMode, bool]:
    """Decode battery level and ANC state from BMAP response frames."""
    battery: BatteryInfo | None = None
    anc = AncMode.UNKNOWN
    uses_modern_cnc = False

    for f in frames:
        if f.block == BLK_STATUS and f.func == FN_BATTERY and f.op in (OP_STATUS, OP_RESULT) and len(f.payload) >= 1:
            lvl = f.payload[0]
            if 0 <= lvl <= 100:
                battery = BatteryInfo(
                    level=lvl,
                    source=BatterySource.VENDOR_SPP,
                    protocol_label="Bose BMAP",
                    updated_at=datetime.now(),
                )
        elif f.block == BLK_SETTINGS and f.func == FN_ANR_LEGACY and f.op in (OP_STATUS, OP_RESULT) and len(f.payload) >= 1:
            val = f.payload[0]
            if val == 0x00:
                anc = AncMode.OFF
            elif val in (0x01, 0x03):
                anc = AncMode.ANC
        elif f.block == BLK_SETTINGS and f.func == FN_CNC_MODERN and f.op in (OP_STATUS, OP_RESULT) and len(f.payload) >= 2:
            uses_modern_cnc = True
            # payload[0] = level (0=max ANC .. 10=full aware/transparency), payload[1] = enabled (1/0)
            level_val, enabled = f.payload[0], f.payload[1]
            if enabled == 0:
                anc = AncMode.OFF
            elif level_val >= 8:
                anc = AncMode.TRANSPARENCY
            else:
                anc = AncMode.ANC

    return battery, anc, uses_modern_cnc


class BoseBmapProtocol(VendorProtocol):
    key = "bose"
    label = "Bose BMAP"
    supports_anc = True
    rfcomm_uuids = (BOSE_BMAP_UUID,)

    def __init__(self) -> None:
        self._modern_cnc_macs: set[str] = set()

    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        if BOSE_BMAP_UUID in rfcomm_uuids:
            return True
        low = device.name.lower()
        return any(h in low for h in BOSE_NAME_HINTS)

    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET))
                await asyncio.sleep(0.06)
                await sess.send(build_bmap_packet(BLK_STATUS, FN_BATTERY, OP_GET))
                await asyncio.sleep(0.05)
                await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_GET))
                await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_GET))
                raw = await sess.drain(total_timeout=1.2, idle_timeout=0.3)
                if raw:
                    break
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue
                return None

        frames = parse_bmap_stream(raw)
        battery, anc, modern = parse_bose_telemetry(frames)
        if modern:
            self._modern_cnc_macs.add(device.address)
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
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                await sess.send(build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET))
                await asyncio.sleep(0.05)

                if device.address in self._modern_cnc_macs:
                    if mode == AncMode.ANC:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x00, 0x01]))
                    elif mode == AncMode.TRANSPARENCY:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x0A, 0x01]))
                    else:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x00, 0x00]))
                    await sess.send(pkt)
                else:
                    if mode == AncMode.ANC:
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_SETGET, bytes([0x01])))
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x00, 0x01])))
                    elif mode == AncMode.TRANSPARENCY:
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_SETGET, bytes([0x03])))
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x0A, 0x01])))
                    else:
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_SETGET, bytes([0x00])))
                        await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC_MODERN, OP_SETGET, bytes([0x00, 0x00])))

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
            return False, f"Bose BMAP 切换失败: {last_exc}"
        label_map = {AncMode.ANC: "高强度降噪", AncMode.TRANSPARENCY: "通透/低降噪", AncMode.OFF: "关闭降噪"}
        return True, f"Bose 已切换至{label_map.get(mode, mode.value)}"
