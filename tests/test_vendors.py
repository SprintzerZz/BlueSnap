"""Comprehensive unit tests for Huawei, Bose, Sony, Apple, Samsung, Fast Pair, Xiaomi & Soundcore protocols."""

from __future__ import annotations

from bluesnap.core.vendors import parse_ble_vendor_advertisement
from bluesnap.core.vendors.apple import APPLE_COMPANY_ID, parse_apple_continuity
from bluesnap.core.vendors.bose import (
    BLK_AUDIO_MODES,
    BLK_SETTINGS,
    BLK_STATUS,
    DIALECT_ANR,
    DIALECT_AUDIO_MODES,
    DIALECT_CNC,
    FN_ANR_LEGACY,
    FN_BATTERY,
    FN_CNC,
    FN_CURRENT_MODE,
    OP_STATUS,
    build_bmap_packet,
    parse_bmap_stream,
    parse_bose_telemetry,
)
from bluesnap.core.vendors.huawei import (
    CMD_ANC_GET,
    CMD_BATTERY_GET,
    build_huawei_anc_set,
    build_huawei_packet,
    parse_huawei_anc,
    parse_huawei_battery,
    parse_huawei_stream,
)
from bluesnap.core.vendors.misc import (
    XIAOMI_COMPANY_ID,
    build_soundcore_packet,
    parse_google_fast_pair_service_data,
    parse_soundcore_state,
    parse_xiaomi_ble_battery,
)
from bluesnap.core.vendors.samsung import (
    MSG_EXTENDED_STATUS_UPDATED,
    MSG_STATUS_UPDATED,
    build_galaxy_buds_packet,
    parse_galaxy_buds_status,
    parse_galaxy_buds_stream,
)
from bluesnap.core.vendors.sony import (
    BAT_INQ_CRADLE,
    BAT_INQ_LEFT_RIGHT,
    BAT_INQ_SINGLE,
    CMD_BATTERY_RET,
    CMD_NCASM_RET,
    DATA_TYPE_MDR,
    build_sony_anc_payload,
    build_sony_frame,
    escape_sony_bytes,
    parse_sony_anc_frames,
    parse_sony_battery_frames,
    parse_sony_stream,
    unescape_sony_bytes,
)
from bluesnap.models import AncMode, BatterySource


def test_huawei_real_freebuds5_capture() -> None:
    # Real 56-byte RFCOMM capture from HUAWEI FreeBuds 5
    raw = bytes.fromhex(
        "5a 00 06 00 0a 0e 01 01 00 a2 6f "
        "5a 00 03 00 01 06 3e bd "
        "5a 00 14 00 01 08 01 01 62 02 03 62 64 64 03 03 00 00 00 04 02 14 0a 5d 7d "
        "5a 00 07 00 2b 2a 01 02 00 00 15 31"
    )
    frames = parse_huawei_stream(raw)
    assert len(frames) == 4

    bat_frame = next(f for f in frames if f.cmd == CMD_BATTERY_GET)
    bat = parse_huawei_battery(bat_frame.tlvs)
    assert bat is not None
    assert bat.level == 98
    assert bat.left == 98
    assert bat.right == 100
    assert bat.case == 100
    assert bat.protocol_label == "Huawei SPP"
    assert bat.format_short() == "L 98% · R 100% · 盒 100%"

    anc_frame = next(f for f in frames if f.cmd == CMD_ANC_GET)
    assert parse_huawei_anc(anc_frame.tlvs) == AncMode.OFF

    # Round-trip ANC SET command frame (0x01 0x02 = active balanced ANC)
    anc_pkt = build_huawei_anc_set(AncMode.ANC)
    parsed_set = parse_huawei_stream(anc_pkt)
    assert len(parsed_set) == 1
    assert parsed_set[0].tlvs[1] == b"\x01\x02"

    light_pkt = build_huawei_anc_set(AncMode.ANC_LIGHT)
    assert parse_huawei_stream(light_pkt)[0].tlvs[1] == b"\x01\x01"

    # Build battery query matches verified TX bytes
    assert build_huawei_packet(CMD_BATTERY_GET, [(1, b""), (2, b""), (3, b"")]).hex(" ") == (
        "5a 00 09 00 01 08 01 00 02 00 03 00 fb b9"
    )


def test_bose_bmap_battery_and_anc() -> None:
    # 1. Legacy QC35 single-byte battery + ANR [0x01 0x06]
    stream = (
        build_bmap_packet(BLK_STATUS, FN_BATTERY, OP_STATUS, bytes([85]))
        + build_bmap_packet(BLK_SETTINGS, FN_ANR_LEGACY, OP_STATUS, bytes([0x01]))
    )
    frames = parse_bmap_stream(stream)
    bat, anc, dialect = parse_bose_telemetry(frames)
    assert bat is not None and bat.level == 85 and bat.protocol_label == "Bose BMAP"
    assert anc == AncMode.ANC
    assert dialect == DIALECT_ANR

    # 2. NC700 CNC [0x01 0x05] 3-byte STATUS (steps=11, 10-level=10 -> Aware, enabled=1)
    stream2 = build_bmap_packet(BLK_SETTINGS, FN_CNC, OP_STATUS, bytes([11, 10, 1]))
    _, anc2, dialect2 = parse_bose_telemetry(parse_bmap_stream(stream2))
    assert anc2 == AncMode.TRANSPARENCY
    assert dialect2 == DIALECT_CNC

    # 3. Real Bose QC Earbuds (0x402F) AudioModes [0x1F 0x03] + 4-byte component L/R battery
    raw_0x402f = bytes.fromhex("02 02 03 08 64 ff ff 01 62 ff ff 02 1f 03 03 01 01")
    bat3, anc3, dialect3 = parse_bose_telemetry(parse_bmap_stream(raw_0x402f))
    assert bat3 is not None and bat3.left == 100 and bat3.right == 98
    assert bat3.format_short() == "L 100% · R 98%"
    assert anc3 == AncMode.TRANSPARENCY
    assert dialect3 == DIALECT_AUDIO_MODES


def test_sony_mdr_framing_battery_and_anc() -> None:
    # Escape/unescape special markers 0x3C, 0x3D, 0x3E
    tricky = bytes([0x11, 0x3C, 0x3D, 0x3E, 0x99])
    assert unescape_sony_bytes(escape_sony_bytes(tricky)) == tricky

    f_lr = build_sony_frame(DATA_TYPE_MDR, 0, bytes([CMD_BATTERY_RET, BAT_INQ_LEFT_RIGHT, 75, 0, 80, 1]))
    f_case = build_sony_frame(DATA_TYPE_MDR, 1, bytes([CMD_BATTERY_RET, BAT_INQ_CRADLE, 60, 0]))
    f_anc = build_sony_frame(DATA_TYPE_MDR, 0, bytes([CMD_NCASM_RET, 0x17, 0x01, 0x00, 0x00, 0x00]))

    frames = parse_sony_stream(f_lr + f_case + f_anc)
    assert len(frames) == 3

    bat = parse_sony_battery_frames(frames)
    assert bat is not None
    assert bat.left == 75 and bat.right == 80 and bat.case == 60
    assert bat.right_charging is True and bat.left_charging is False
    assert bat.protocol_label == "Sony MDR"

    assert parse_sony_anc_frames(frames) == AncMode.ANC
    assert build_sony_anc_payload(AncMode.TRANSPARENCY, v2=True)[3] == 0x01

    # Over-ear single battery (WH-1000XM4/XM5)
    f_single = build_sony_frame(DATA_TYPE_MDR, 0, bytes([CMD_BATTERY_RET, BAT_INQ_SINGLE, 90, 0]))
    bat_single = parse_sony_battery_frames(parse_sony_stream(f_single))
    assert bat_single is not None and bat_single.level == 90


def test_apple_airpods_models_and_flags() -> None:
    # AirPods Pro 2 USB-C (0x2420), flipped bit=0 (swapped L/R), raw high=7(R), low=9(L), case=5, R charging
    payload = bytearray(27)
    payload[0] = 0x07
    payload[1] = 0x19
    payload[3] = 0x24
    payload[4] = 0x20
    payload[5] = 0x00  # flipped -> raw_left/raw_right swap
    payload[6] = (7 << 4) | 9
    payload[7] = (0x02 << 4) | 5  # bit1 -> swapped to right_charging

    info = parse_apple_continuity(APPLE_COMPANY_ID, bytes(payload))
    assert info is not None
    assert info.model_hint == "AirPods Pro (2nd Gen USB-C)"
    assert info.left == 90 and info.right == 70 and info.case == 50
    assert info.right_charging is True and info.left_charging is False
    assert info.protocol_label == "Apple BLE"

    # AirPods Max (0x0A20) single battery
    payload_max = bytearray(27)
    payload_max[0], payload_max[1] = 0x07, 0x19
    payload_max[3], payload_max[4] = 0x0A, 0x20
    payload_max[5] = 0x02
    payload_max[6] = (8 << 4) | 0x0F
    payload_max[7] = 0x0F
    max_info = parse_apple_continuity(APPLE_COMPANY_ID, bytes(payload_max))
    assert max_info is not None
    assert max_info.model_hint == "AirPods Max"
    assert max_info.level == 80
    assert max_info.has_tws_detail is False


def test_samsung_galaxy_buds_protocol() -> None:
    # EXTENDED_STATUS_UPDATED (0x61): rev=1, ear=0, L=82, R=79, coupled=1, main=0, place=0x11, case=55, amb=0, ..., byte24=1(ANC)
    payload = bytearray(26)
    payload[0] = 1
    payload[2] = 82
    payload[3] = 79
    payload[7] = 55
    payload[24] = 1  # ANC active
    pkt = build_galaxy_buds_packet(MSG_EXTENDED_STATUS_UPDATED, bytes(payload))
    frames = parse_galaxy_buds_stream(pkt)
    assert len(frames) == 1
    bat, anc = parse_galaxy_buds_status(frames)
    assert bat is not None
    assert bat.left == 82 and bat.right == 79 and bat.case == 55
    assert bat.protocol_label == "Galaxy Buds"
    assert anc == AncMode.ANC

    # Also test STATUS_UPDATED (0x60)
    pkt2 = build_galaxy_buds_packet(MSG_STATUS_UPDATED, bytes([1, 65, 68, 1, 0, 0x11, 40]))
    bat2, _ = parse_galaxy_buds_status(parse_galaxy_buds_stream(pkt2))
    assert bat2 is not None and bat2.left == 65 and bat2.right == 68 and bat2.case == 40


def test_fast_pair_xiaomi_and_soundcore() -> None:
    # Google Fast Pair 0xFE2C: flags=0x00, filter(len=2, type=0 -> 0x20, 0xAA, 0xBB), battery(len=3, type=3 -> 0x33, L=85, R=90|chg, C=50)
    fp_data = bytes([0x00, 0x20, 0xAA, 0xBB, 0x33, 85, 90 | 0x80, 50])
    fp = parse_google_fast_pair_service_data(fp_data)
    assert fp is not None
    assert fp.left == 85 and fp.right == 90 and fp.case == 50
    assert fp.right_charging is True and fp.protocol_label == "Fast Pair"

    # Unified BLE dispatcher
    fp2 = parse_ble_vendor_advertisement(service_data_map={0xFE2C: fp_data})
    assert fp2 is not None and fp2.left == 85

    # Xiaomi BLE 0x038F
    mi_data = bytearray(14)
    mi_data[0], mi_data[1] = 0x01, 0x02
    mi_data[10], mi_data[11], mi_data[12] = 70, 75, 80 | 0x80
    mi = parse_xiaomi_ble_battery(XIAOMI_COMPANY_ID, bytes(mi_data))
    assert mi is not None and mi.left == 70 and mi.right == 75 and mi.case == 80 and mi.case_charging is True

    # Anker Soundcore packet build & state parse
    tx = build_soundcore_packet(0x01, 0x01)
    assert tx[:2] == b"\x08\xee" and (sum(tx[:-1]) & 0xFF) == tx[-1]

    rx = bytes([0x09, 0xFF, 0x00, 0x00, 0x01, 0x01, 0x01, 0x0E, 0x00, 4, 1, 0, 0, 0x00])
    sc_bat, _ = parse_soundcore_state(rx)
    assert sc_bat is not None and sc_bat.level == 80 and sc_bat.is_charging is True and sc_bat.source == BatterySource.VENDOR_SPP
