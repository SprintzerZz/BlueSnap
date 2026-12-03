"""Apple AirPods & Beats BLE Continuity (0x004C) battery & model parser.

References: AirPodsDesktop (SpriteOvO/AirPodsDesktop), OpenPods, MagicPods.
Parses zero-connection Proximity Pairing (0x07) broadcasts for:
- Exact Apple/Beats model name (20+ models)
- Left / Right / Charging Case battery (0..100%)
- Individual Left / Right / Case charging status
"""

from __future__ import annotations

from datetime import datetime

from bluesnap.models import BatteryInfo, BatterySource

APPLE_COMPANY_ID = 0x004C

# Big-endian 16-bit model IDs located at bytes [3:5] of Apple 0x07 Proximity Pairing payload
APPLE_AUDIO_MODELS: dict[int, str] = {
    0x0220: "AirPods (1st Gen)",
    0x0F20: "AirPods (2nd Gen)",
    0x1320: "AirPods (3rd Gen)",
    0x1920: "AirPods (4th Gen)",
    0x1B20: "AirPods (4th Gen ANC)",
    0x0E20: "AirPods Pro",
    0x1420: "AirPods Pro (2nd Gen)",
    0x2420: "AirPods Pro (2nd Gen USB-C)",
    0x0A20: "AirPods Max",
    0x1F20: "AirPods Max (USB-C)",
    0x0320: "Powerbeats3",
    0x0520: "BeatsX",
    0x0620: "Beats Solo3",
    0x0920: "Beats Studio3",
    0x0B20: "Powerbeats Pro",
    0x0C20: "Beats Solo Pro",
    0x0D20: "Powerbeats 4",
    0x1020: "Beats Flex",
    0x1120: "Beats Studio Buds",
    0x1220: "Beats Fit Pro",
    0x1620: "Beats Studio Buds+",
    0x1720: "Beats Studio Pro",
    0x2520: "Beats Solo 4",
    0x2620: "Beats Solo Buds",
}

SINGLE_HEADSET_MODELS = {0x0A20, 0x1F20, 0x0620, 0x0920, 0x0C20, 0x1720, 0x2520, 0x0520, 0x1020}


def parse_apple_continuity(company_id: int, data: bytes) -> BatteryInfo | None:
    """Parse Apple Continuity Proximity Pairing (0x07) BLE manufacturer data.

    Layout (27 bytes starting at message type 0x07):
      [0] = 0x07 (Proximity Pairing)
      [1] = 0x19 (Length = 25)
      [2] = pairing status
      [3:5] = 16-bit model ID (big-endian, e.g., 0x1420 = AirPods Pro 2)
      [5] = status byte (bit 1 == 0 means left/right nibbles are flipped)
      [6] = left (high nibble) & right (low nibble) battery (0..10 -> *10%, 15 = absent)
      [7] = charging flags (high nibble: bit0=R, bit1=L, bit2=Case) & case battery (low nibble)
    """
    if company_id != APPLE_COMPANY_ID or len(data) < 27:
        return None
    if data[0] != 0x07 or data[1] != 0x19:
        return None

    model_id = (data[3] << 8) | data[4]
    model_name = APPLE_AUDIO_MODELS.get(model_id, "AirPods / Beats")

    status = data[5]
    is_flipped = (status & 0x02) == 0

    raw_left = (data[6] >> 4) & 0x0F
    raw_right = data[6] & 0x0F
    charge_flags = (data[7] >> 4) & 0x0F
    raw_case = data[7] & 0x0F

    r_chg = bool(charge_flags & 0x01)
    l_chg = bool(charge_flags & 0x02)
    c_chg = bool(charge_flags & 0x04)

    if is_flipped:
        raw_left, raw_right = raw_right, raw_left
        l_chg, r_chg = r_chg, l_chg

    def _decode(nibble: int) -> int | None:
        if 0 <= nibble <= 10:
            return min(100, nibble * 10)
        return None

    left = _decode(raw_left)
    right = _decode(raw_right)
    case = _decode(raw_case)

    if left is None and right is None and case is None:
        return None

    # Over-ear models (AirPods Max / Beats Studio) report a single unified battery level
    if model_id in SINGLE_HEADSET_MODELS:
        single = left if left is not None else (right if right is not None else case)
        return BatteryInfo(
            level=single,
            is_charging=l_chg or r_chg or c_chg,
            source=BatterySource.ADV,
            protocol_label="Apple BLE",
            model_hint=model_name,
            updated_at=datetime.now(),
        )

    ear_vals = [v for v in (left, right) if v is not None]
    primary = min(ear_vals) if ear_vals else case

    return BatteryInfo(
        level=primary,
        left=left,
        right=right,
        case=case,
        is_charging=l_chg or r_chg,
        left_charging=l_chg,
        right_charging=r_chg,
        case_charging=c_chg,
        source=BatterySource.ADV,
        protocol_label="Apple BLE",
        model_hint=model_name,
        updated_at=datetime.now(),
    )
