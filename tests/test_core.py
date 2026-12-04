"""Unit & integration tests for BlueSnap core models, config, battery parsers, and Win32 layer."""

from __future__ import annotations

import tempfile
from pathlib import Path

from bluesnap.config import BlueSnapConfig, ConfigStore
from bluesnap.i18n import STRINGS, resolve_language, tr
from bluesnap.core.battery import APPLE_COMPANY_ID, parse_apple_airpods_advertisement
from bluesnap.core.win32_bluetooth import (
    enum_win32_classic_devices,
    enumerate_bt_audio_endpoints,
    extract_mac_from_id,
    read_pnp_batteries,
)
from bluesnap.models import (
    BatteryInfo,
    BatterySource,
    DeviceCategory,
    infer_category,
    normalize_mac,
)


def test_normalize_mac_variants() -> None:
    assert normalize_mac("aa:bb:cc:dd:ee:ff") == "AABBCCDDEEFF"
    assert normalize_mac("11-22-33-44-55-66") == "112233445566"
    assert normalize_mac(0xAABBCCDDEEFF) == "AABBCCDDEEFF"


def test_extract_mac_ignores_bluetooth_base_uuid() -> None:
    # Must NOT extract 00805F9B34FB (the Bluetooth Base UUID suffix)
    pnp_id = (
        r"{2}.\\?\bthenum#{0000110b-0000-1000-8000-00805f9b34fb}_vid&0001027d_pid&410a"
        r"#7&90018ee&0&aabbccddeeff_c00000000#{6994ad04-93ef-11d0-a3cc-00a0c9223196}\src"
    )
    assert extract_mac_from_id(pnp_id) == "AABBCCDDEEFF"
    assert extract_mac_from_id("BTHLE\\DEV_112233445566\\7&1BE567B1&0&112233445566") == "112233445566"
    assert extract_mac_from_id("{0000110b-0000-1000-8000-00805f9b34fb}") is None


def test_infer_category_uses_aep_and_name() -> None:
    assert infer_category("HUAWEI FreeBuds 5", is_audio=True, aep_categories=["Audio.Headphone"]) == DeviceCategory.EARBUDS
    assert infer_category("Keychron K2", aep_categories=["Input.Keyboard"]) == DeviceCategory.KEYBOARD
    assert infer_category("Logitech Pebble", aep_categories=["Input.Mouse"]) == DeviceCategory.MOUSE
    assert infer_category("Bose QC45", is_audio=True, aep_categories=["Audio.Headphone"]) == DeviceCategory.HEADPHONES


def test_parse_apple_airpods_advertisement() -> None:
    # Construct valid 27-byte Apple Proximity Pairing packet:
    # status bit 1 set (not flipped), left=8 (80%), right=9 (90%), case=6 (60%), charging=case(0x04)
    payload = bytearray(27)
    payload[0] = 0x07
    payload[1] = 0x19
    payload[5] = 0x02  # not flipped
    payload[6] = (8 << 4) | 9
    payload[7] = (0x04 << 4) | 6

    info = parse_apple_airpods_advertisement(APPLE_COMPANY_ID, bytes(payload))
    assert info is not None
    assert info.source == BatterySource.ADV
    assert info.left == 80
    assert info.right == 90
    assert info.case == 60
    assert info.primary_level == 80
    assert info.case_charging is True
    assert info.format_short() == "L 80% · R 90% · 盒 60%⚡"

    # Non-Apple company ID returns None
    assert parse_apple_airpods_advertisement(0x0006, bytes(payload)) is None
    # Short payload returns None
    assert parse_apple_airpods_advertisement(APPLE_COMPANY_ID, b"\x07\x19\x00") is None


def test_config_store_roundtrip() -> None:
    with tempfile.TemporaryDirectory(prefix="bluesnap_test_", dir=Path.cwd()) as tmp:
        cfg_file = Path(tmp) / "config.json"
        store = ConfigStore(path=cfg_file)
        assert isinstance(store.config, BlueSnapConfig)
        assert store.config.toggle_pin("aabbccddeeff") is True
        store.config.low_battery_threshold = 25
        store.config.language = "en"
        store.save()

        reloaded = ConfigStore(path=cfg_file)
        assert reloaded.config.is_pinned("AABBCCDDEEFF") is True
        assert reloaded.config.low_battery_threshold == 25
        assert reloaded.config.language == "en"
        assert reloaded.config.toggle_pin("AABBCCDDEEFF") is False


def test_i18n_dictionary_parity_and_resolution() -> None:
    zh_keys = set(STRINGS["zh"].keys())
    en_keys = set(STRINGS["en"].keys())
    assert zh_keys == en_keys
    assert len(zh_keys) > 30
    for key in zh_keys:
        assert STRINGS["zh"][key].strip()
        assert STRINGS["en"][key].strip()

    assert resolve_language("zh") == "zh"
    assert resolve_language("en") == "en"
    assert resolve_language("system") in ("zh", "en")
    assert tr("tip_settings", "en") == "Settings"
    assert tr("tip_settings", "zh") == "设置"
    assert tr("connected_count", "en", n=2) == "2 connected"
    assert tr("connected_count", "zh", n=2) == "2 已连接"


def test_battery_info_short_format() -> None:
    b = BatteryInfo(level=85, source=BatterySource.PNP)
    assert b.primary_level == 85
    assert b.format_short() == "85%"


def test_win32_native_queries_run_cleanly() -> None:
    # Smoke test native Win32 SetupAPI, BluetoothAPIs, and Core Audio COM calls
    bats = read_pnp_batteries()
    assert isinstance(bats, dict)
    for mac, entry in bats.items():
        assert len(mac) == 12
        assert 0 <= entry.battery <= 100

    classic = enum_win32_classic_devices(issue_inquiry=False)
    assert isinstance(classic, list)

    eps = enumerate_bt_audio_endpoints()
    assert isinstance(eps, list)
    for ep in eps:
        assert len(ep.mac) == 12
        assert ep.endpoint_id
