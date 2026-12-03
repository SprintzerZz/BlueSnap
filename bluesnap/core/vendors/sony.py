"""Sony MDR v1/v2 RFCOMM protocol for WH/WF-1000X, LinkBuds, ULT WEAR, WH-CH series.

References: Plutoberth/SonyHeadphonesClient, mos9527/SonyHeadphonesClient, AmitRajput-Dev/SonyBridge.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry
from bluesnap.models import AncMode, BatteryInfo, BatterySource, BluetoothDeviceInfo

SONY_MDR_V2_UUID = "956c7b26-d49a-4ba8-b03f-b17d393cb6e2"
SONY_MDR_V2_ALT_UUID = "956c7b26-b496-4447-ad7b-3a47900d8c86"
SONY_MDR_V1_UUID = "96cc203e-5068-46ad-b32d-e316f5e069ba"

SONY_NAME_HINTS = (
    "wh-1000",
    "wf-1000",
    "wh-ch",
    "wf-c",
    "linkbuds",
    "ult wear",
    "mdr-",
    "sony",
    "inzone",
)

START_MARKER = 0x3E
END_MARKER = 0x3C
ESCAPE_BYTE = 0x3D

DATA_TYPE_ACK = 0x01
DATA_TYPE_MDR = 0x0C
DATA_TYPE_MDR_NO2 = 0x0E

# Sony MDR Command IDs
CMD_BATTERY_GET = 0x10
CMD_BATTERY_RET = 0x11
CMD_NCASM_GET = 0x66
CMD_NCASM_RET = 0x67
CMD_NCASM_SET = 0x68
CMD_NCASM_NTFY = 0x69

# Battery inquiry types
BAT_INQ_SINGLE = 0x00
BAT_INQ_LEFT_RIGHT = 0x01
BAT_INQ_CRADLE = 0x02


def escape_sony_bytes(raw: bytes) -> bytes:
    out = bytearray()
    for b in raw:
        if b in (END_MARKER, ESCAPE_BYTE, START_MARKER):
            out.append(ESCAPE_BYTE)
            out.append((b & 0xEF))  # 0x3C->0x2C, 0x3D->0x2D, 0x3E->0x2E
        else:
            out.append(b)
    return bytes(out)


def unescape_sony_bytes(raw: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == ESCAPE_BYTE and i + 1 < n:
            out.append(raw[i + 1] | 0x10)
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return bytes(out)


def build_sony_frame(data_type: int, seq: int, payload: bytes) -> bytes:
    """Wrap payload in Sony MDR 0x3E ... 0x3C framed packet with 8-bit sum checksum."""
    inner = bytes([data_type & 0xFF, seq & 0xFF]) + len(payload).to_bytes(4, "big") + payload
    checksum = sum(inner) & 0xFF
    escaped = escape_sony_bytes(inner + bytes([checksum]))
    return bytes([START_MARKER]) + escaped + bytes([END_MARKER])


@dataclass(slots=True)
class SonyFrame:
    data_type: int
    seq: int
    payload: bytes


def parse_sony_stream(raw: bytes) -> list[SonyFrame]:
    """Decode all checksum-verified Sony MDR frames from a raw RFCOMM stream."""
    frames: list[SonyFrame] = []
    idx = 0
    n = len(raw)
    while idx < n:
        start = raw.find(bytes([START_MARKER]), idx)
        if start == -1:
            break
        end = raw.find(bytes([END_MARKER]), start + 1)
        if end == -1:
            break
        inner = unescape_sony_bytes(raw[start + 1 : end])
        idx = end + 1
        if len(inner) < 7:
            continue
        body, chk = inner[:-1], inner[-1]
        if (sum(body) & 0xFF) != chk:
            continue
        data_type = body[0]
        seq = body[1]
        plen = int.from_bytes(body[2:6], "big")
        if len(body) < 6 + plen:
            continue
        frames.append(SonyFrame(data_type=data_type, seq=seq, payload=body[6 : 6 + plen]))
    return frames


def parse_sony_battery_frames(frames: list[SonyFrame]) -> BatteryInfo | None:
    """Parse Sony 0x11 BATTERY_RET responses (single headset, L/R earbuds, and charging case)."""
    single: int | None = None
    left: int | None = None
    right: int | None = None
    case: int | None = None
    chg = l_chg = r_chg = c_chg = False

    for f in frames:
        if f.data_type not in (DATA_TYPE_MDR, DATA_TYPE_MDR_NO2):
            continue
        p = f.payload
        if len(p) < 4 or p[0] != CMD_BATTERY_RET:
            continue
        inq = p[1]
        if inq == BAT_INQ_SINGLE and len(p) >= 4:
            if 0 <= p[2] <= 100:
                single = p[2]
            chg = bool(p[3])
        elif inq == BAT_INQ_LEFT_RIGHT and len(p) >= 6:
            if 0 <= p[2] <= 100:
                left = p[2]
            l_chg = bool(p[3])
            if 0 <= p[4] <= 100:
                right = p[4]
            r_chg = bool(p[5])
        elif inq == BAT_INQ_CRADLE and len(p) >= 4:
            if 0 <= p[2] <= 100:
                case = p[2]
            c_chg = bool(p[3])

    if single is None and left is None and right is None and case is None:
        return None

    return BatteryInfo(
        level=single,
        left=left,
        right=right,
        case=case,
        is_charging=chg or l_chg or r_chg,
        left_charging=l_chg,
        right_charging=r_chg,
        case_charging=c_chg,
        source=BatterySource.VENDOR_SPP,
        protocol_label="Sony MDR",
        updated_at=datetime.now(),
    )


def parse_sony_anc_frames(frames: list[SonyFrame]) -> AncMode:
    """Parse Sony 0x67 / 0x69 NCASM response payload."""
    for f in frames:
        if f.data_type not in (DATA_TYPE_MDR, DATA_TYPE_MDR_NO2):
            continue
        p = f.payload
        if len(p) < 5 or p[0] not in (CMD_NCASM_RET, CMD_NCASM_NTFY):
            continue
        # Protocol v1 & v2 common fields: p[2]=effect(0=off,1=on), p[3]=nc_asm_mode / asm_effect
        effect = p[2]
        if effect == 0x00:
            return AncMode.OFF
        # In Sony MDR v1 (0x02): p[3]=nc_val (2=NC, 1=Wind, 0=Off), p[5]=asm_level
        # In Sony MDR v2 (0x17): p[3]=value (0=NC, 1=ASM)
        if p[1] == 0x17 and len(p) >= 4:
            return AncMode.ANC if p[3] == 0x00 else AncMode.TRANSPARENCY
        if len(p) >= 6:
            asm_lvl = p[5]
            return AncMode.TRANSPARENCY if asm_lvl > 0 else AncMode.ANC
        return AncMode.ANC
    return AncMode.UNKNOWN


def build_sony_anc_payload(mode: AncMode, v2: bool = True) -> bytes:
    """Build Sony 0x68 NCASM_SET_PARAM payload."""
    if v2:
        # V2 NC/ASM (0x17): [cmd, inq=0x17, effect(0/1), mode(0=NC, 1=ASM), voice(0), level(0..20)]
        if mode == AncMode.ANC:
            return bytes([CMD_NCASM_SET, 0x17, 0x01, 0x00, 0x00, 0x00])
        if mode == AncMode.TRANSPARENCY:
            return bytes([CMD_NCASM_SET, 0x17, 0x01, 0x01, 0x00, 0x14])
        return bytes([CMD_NCASM_SET, 0x17, 0x00, 0x00, 0x00, 0x00])
    # V1 NC/ASM (0x02): [cmd, inq=0x02, effect, nc_type=0x01, nc_val, asm_type=0x01, asm_id=0x00, asm_lvl]
    if mode == AncMode.ANC:
        return bytes([CMD_NCASM_SET, 0x02, 0x01, 0x01, 0x02, 0x01, 0x00, 0x00])
    if mode == AncMode.TRANSPARENCY:
        return bytes([CMD_NCASM_SET, 0x02, 0x01, 0x01, 0x00, 0x01, 0x00, 0x14])
    return bytes([CMD_NCASM_SET, 0x02, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00])


class SonyMdrProtocol(VendorProtocol):
    key = "sony"
    label = "Sony MDR"
    supports_anc = True
    rfcomm_uuids = (SONY_MDR_V2_UUID, SONY_MDR_V2_ALT_UUID, SONY_MDR_V1_UUID)

    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        if any(u in rfcomm_uuids for u in self.rfcomm_uuids):
            return True
        low = device.name.lower()
        return any(h in low for h in SONY_NAME_HINTS)

    def __init__(self) -> None:
        self._seq: dict[str, int] = {}

    def _next_seq(self, mac: str) -> int:
        s = self._seq.get(mac, 0)
        self._seq[mac] = s ^ 1
        return s

    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        raw = b""
        for attempt in range(2):
            try:
                sess = await pool.acquire(device.address, self.rfcomm_uuids)
                is_v2 = sess.matched_uuid != SONY_MDR_V1_UUID
                queries = [
                    bytes([CMD_BATTERY_GET, BAT_INQ_SINGLE]),
                    bytes([CMD_BATTERY_GET, BAT_INQ_LEFT_RIGHT]),
                    bytes([CMD_BATTERY_GET, BAT_INQ_CRADLE]),
                    bytes([CMD_NCASM_GET, 0x17 if is_v2 else 0x02]),
                ]
                for q in queries:
                    await sess.send(build_sony_frame(DATA_TYPE_MDR, self._next_seq(device.address), q))
                    await asyncio.sleep(0.06)
                raw = await sess.drain(total_timeout=1.3, idle_timeout=0.3)
                if raw:
                    break
                pool.drop(device.address)
            except Exception:
                pool.drop(device.address)
                if attempt == 0:
                    await asyncio.sleep(0.4)
                    continue
                return None

        frames = parse_sony_stream(raw)
        battery = parse_sony_battery_frames(frames)
        anc = parse_sony_anc_frames(frames)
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
                is_v2 = sess.matched_uuid != SONY_MDR_V1_UUID
                payload = build_sony_anc_payload(mode, v2=is_v2)
                await sess.send(build_sony_frame(DATA_TYPE_MDR, self._next_seq(device.address), payload))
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
            return False, f"Sony MDR 切换失败: {last_exc}"
        label_map = {AncMode.ANC: "降噪模式", AncMode.TRANSPARENCY: "环境声模式", AncMode.OFF: "关闭降噪"}
        return True, f"Sony 已切换至{label_map.get(mode, mode.value)}"
