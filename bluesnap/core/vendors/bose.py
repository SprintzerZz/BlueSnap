"""Bose BMAP (Bose Management and Audio Protocol) over RFCOMM Channel 8 / 2 / UUID.

References: aaronsb/bosectl, silverpoetry/HyperEars, Denton-L/based-connect.
Supports:
- AudioModes [0x1F 0x03]: QuietComfort Earbuds (0x402F), QC45, QC Earbuds II, QC Ultra, QC Headphones
- CNC [0x01 0x05]: Noise Cancelling Headphones 700 (NC700)
- ANR [0x01 0x06]: QuietComfort 35 / QC35 II
- Battery [0x02 0x02]: both single-byte (over-ear) and 4-byte multi-component (L/R/Case TWS)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

BOSE_BMAP_UUID = "00000000-deca-fade-deca-deafdecacaff"
BOSE_RFCOMM_CHANNELS = (8, 2)
BOSE_NAME_HINTS = ("bose", "qc35", "qc45", "qc ultra", "quietcomfort", "nc700", "soundlink", "soundsport")

# BMAP Function Blocks
BLK_PRODUCT_INFO = 0x00
BLK_SETTINGS = 0x01
BLK_STATUS = 0x02
BLK_AUDIO_MODES = 0x1F

# BMAP Operators
OP_SET = 0x00
OP_GET = 0x01
OP_SETGET = 0x02
OP_STATUS = 0x03
OP_ERROR = 0x04
OP_START = 0x05
OP_RESULT = 0x06
OP_PROCESSING = 0x07

# Key Function IDs
FN_INIT = 0x01           # Block 0x00: BMAP version / init handshake
FN_PRODUCT_ID = 0x03     # Block 0x00: Product ID & variant
FN_BATTERY = 0x02        # Block 0x02: Battery level (1B single or 4B*N components)
FN_CNC = 0x05            # Block 0x01: NC700 / QC Earbuds CNC (steps, 10-level, enabled)
FN_ANR_LEGACY = 0x06     # Block 0x01: QC35 II ANR (0=off, 1=high, 2=wind, 3=low)
FN_CURRENT_MODE = 0x03   # Block 0x1F: AudioModes current mode (0=Quiet, 1=Aware)

# Bose BMAP dialect identifiers
DIALECT_AUDIO_MODES = "audio_modes"
DIALECT_CNC = "cnc"
DIALECT_ANR = "anr"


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


def parse_bose_battery_payload(payload: bytes) -> BatteryInfo | None:
    """Decode BMAP [0x02 0x02] battery payload (1B legacy or 4B*N component tuples).

    Component layout: [percent, rem_min_hi, rem_min_lo, component_id]
      component_id: 0=single/headset, 1=left, 2=right, 3=case, 4=system
    """
    if not payload:
        return None

    # Multi-component format (4 bytes per component: QC Earbuds, QC45, QC Ultra, etc.)
    if len(payload) >= 4 and len(payload) % 4 == 0:
        single = left = right = case = None
        for i in range(0, len(payload), 4):
            pct = payload[i]
            comp = payload[i + 3]
            if not (0 <= pct <= 100):
                continue
            if comp == 1:
                left = pct
            elif comp == 2:
                right = pct
            elif comp == 3:
                case = pct
            elif comp in (0, 4) and single is None:
                single = pct

        if any(v is not None for v in (left, right, case)):
            return BatteryInfo(
                left=left,
                right=right,
                case=case,
                source=BatterySource.VENDOR_SPP,
                protocol_label="Bose BMAP",
                updated_at=datetime.now(),
            )
        if single is not None:
            return BatteryInfo(
                level=single,
                source=BatterySource.VENDOR_SPP,
                protocol_label="Bose BMAP",
                updated_at=datetime.now(),
            )

    # Legacy single-byte battery (QC35 / QC35 II / SoundLink)
    lvl = payload[0]
    if 0 <= lvl <= 100:
        return BatteryInfo(
            level=lvl,
            source=BatterySource.VENDOR_SPP,
            protocol_label="Bose BMAP",
            updated_at=datetime.now(),
        )
    return None


def parse_bose_telemetry(frames: list[BmapFrame]) -> tuple[BatteryInfo | None, AncMode, str]:
    """Decode battery level, current ANC mode, and detected BMAP dialect from response frames."""
    battery: BatteryInfo | None = None
    anc_audio_modes = AncMode.UNKNOWN
    anc_cnc = AncMode.UNKNOWN
    anc_anr = AncMode.UNKNOWN
    has_audio_modes = False
    has_cnc = False
    has_anr = False

    for f in frames:
        if f.op not in (OP_STATUS, OP_RESULT):
            continue

        if f.block == BLK_STATUS and f.func == FN_BATTERY:
            parsed = parse_bose_battery_payload(f.payload)
            if parsed is not None:
                battery = parsed

        elif f.block == BLK_AUDIO_MODES and f.func == FN_CURRENT_MODE and len(f.payload) >= 1:
            has_audio_modes = True
            mode_idx = f.payload[0]
            if mode_idx == 0:
                anc_audio_modes = AncMode.ANC
            elif mode_idx == 1:
                anc_audio_modes = AncMode.TRANSPARENCY

        elif f.block == BLK_SETTINGS and f.func == FN_CNC and len(f.payload) >= 2:
            has_cnc = True
            # 3-byte STATUS: [steps, 10-level, enabled]; 2-byte fallback: [10-level, enabled]
            if len(f.payload) >= 3:
                inv_level, enabled = f.payload[1], f.payload[2]
            else:
                inv_level, enabled = f.payload[0], f.payload[1]
            if enabled == 0:
                anc_cnc = AncMode.OFF
            elif inv_level >= 8:
                anc_cnc = AncMode.TRANSPARENCY
            else:
                anc_cnc = AncMode.ANC

        elif f.block == BLK_SETTINGS and f.func == FN_ANR_LEGACY and len(f.payload) >= 1:
            has_anr = True
            val = f.payload[0]
            if val == 0x00:
                anc_anr = AncMode.OFF
            elif val == 0x01:
                anc_anr = AncMode.ANC
            elif val in (0x02, 0x03):
                anc_anr = AncMode.ANC_LIGHT

    # Priority order: AudioModes (modern QC Earbuds/QC45/Ultra) > CNC (NC700) > ANR (QC35)
    if has_audio_modes:
        return battery, anc_audio_modes, DIALECT_AUDIO_MODES
    if has_cnc:
        return battery, anc_cnc, DIALECT_CNC
    if has_anr:
        return battery, anc_anr, DIALECT_ANR
    return battery, AncMode.UNKNOWN, ""


class BoseBmapProtocol(VendorProtocol):
    key = "bose"
    label = "Bose BMAP"
    supports_anc = True
    rfcomm_uuids = (BOSE_BMAP_UUID,)

    def __init__(self) -> None:
        self._dialect_by_mac: dict[str, str] = {}

    def supported_modes_for(self, device: BluetoothDeviceInfo) -> tuple[AncMode, ...]:
        dialect = self._dialect_by_mac.get(device.address, "")
        if dialect == DIALECT_AUDIO_MODES:
            # Modern Bose AudioModes (QC Earbuds, QC45, QC Ultra) only have Quiet (ANC) & Aware (Transparency)
            return (AncMode.ANC, AncMode.TRANSPARENCY)
        if dialect == DIALECT_ANR:
            return (AncMode.ANC, AncMode.ANC_LIGHT, AncMode.OFF)
        return (AncMode.ANC, AncMode.TRANSPARENCY, AncMode.OFF)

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
                sess = await pool.acquire(
                    device.address,
                    candidate_uuids=self.rfcomm_uuids,
                    channels=BOSE_RFCOMM_CHANNELS,
                )
                await sess.send(build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET))
                await asyncio.sleep(0.06)
                await sess.send(build_bmap_packet(BLK_PRODUCT_INFO, FN_PRODUCT_ID, OP_GET))
                await sess.send(build_bmap_packet(BLK_STATUS, FN_BATTERY, OP_GET))
                await sess.send(build_bmap_packet(BLK_AUDIO_MODES, FN_CURRENT_MODE, OP_GET))
                await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET))
                await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_GET))
                raw = await sess.drain(total_timeout=1.1, idle_timeout=0.25)
                if raw:
                    break
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.35)
                    continue
                return None

        frames = parse_bmap_stream(raw)
        battery, anc, dialect = parse_bose_telemetry(frames)
        if dialect:
            self._dialect_by_mac[device.address] = dialect

        if battery is None and anc == AncMode.UNKNOWN:
            return None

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
        dialect = self._dialect_by_mac.get(device.address, "")
        if dialect == DIALECT_AUDIO_MODES and mode == AncMode.OFF:
            return False, "该 Bose 型号仅支持消噪（Quiet）与通透（Aware）模式"

        last_exc: Exception | None = None
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(
                    device.address,
                    candidate_uuids=self.rfcomm_uuids,
                    channels=BOSE_RFCOMM_CHANNELS,
                )
                await sess.drain(total_timeout=0.08, idle_timeout=0.05)

                # If dialect wasn't probed yet, probe quickly before sending write
                if not dialect:
                    await sess.send(build_bmap_packet(BLK_PRODUCT_INFO, FN_INIT, OP_GET))
                    await sess.send(build_bmap_packet(BLK_AUDIO_MODES, FN_CURRENT_MODE, OP_GET))
                    await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET))
                    await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_GET))
                    probe_raw = await sess.drain(total_timeout=0.6, idle_timeout=0.2)
                    _, _, detected = parse_bose_telemetry(parse_bmap_stream(probe_raw))
                    if detected:
                        dialect = detected
                        self._dialect_by_mac[device.address] = detected

                if dialect == DIALECT_AUDIO_MODES:
                    # START [0x1F 0x03]: payload = [modeIndex (0=Quiet, 1=Aware), voicePrompt (1=on)]
                    mode_idx = 0x00 if mode == AncMode.ANC else 0x01
                    await sess.send(
                        build_bmap_packet(BLK_AUDIO_MODES, FN_CURRENT_MODE, OP_START, bytes([mode_idx, 0x01]))
                    )
                    await asyncio.sleep(0.22)
                    await sess.send(build_bmap_packet(BLK_AUDIO_MODES, FN_CURRENT_MODE, OP_GET))
                elif dialect == DIALECT_CNC:
                    if mode == AncMode.ANC:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_SETGET, bytes([0x00, 0x01]))
                    elif mode == AncMode.TRANSPARENCY:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_SETGET, bytes([0x0A, 0x01]))
                    else:
                        pkt = build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_SETGET, bytes([0x00, 0x00]))
                    await sess.send(pkt)
                    await asyncio.sleep(0.18)
                    await sess.send(build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_GET))
                else:
                    # Legacy QC35 ANR [0x01 0x06]
                    val = {AncMode.ANC: 0x01, AncMode.ANC_LIGHT: 0x03, AncMode.TRANSPARENCY: 0x03, AncMode.OFF: 0x00}.get(
                        mode, 0x00
                    )
                    await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_SETGET, bytes([val])))
                    await asyncio.sleep(0.18)
                    await sess.send(build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_GET))

                raw = await sess.drain(total_timeout=0.75, idle_timeout=0.22)
                last_exc = None
                break
            except Exception as exc:
                pool.drop(device.address)
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue

        if last_exc is not None:
            return False, f"Bose BMAP 切换失败: {last_exc}"

        _, actual, _ = parse_bose_telemetry(parse_bmap_stream(raw))
        label_map = {
            AncMode.ANC: "消噪模式 (Quiet)",
            AncMode.ANC_LIGHT: "低降噪模式",
            AncMode.TRANSPARENCY: "通透模式 (Aware)",
            AncMode.OFF: "关闭降噪",
        }
        if actual == mode or actual == AncMode.UNKNOWN:
            return True, f"Bose 已切换至{label_map.get(mode, mode.value)}"
        return False, "Bose 未响应模式切换"
