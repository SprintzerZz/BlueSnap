"""Unit & integration tests for BlueSnap core models, config, battery parsers, and Win32 layer."""

from __future__ import annotations

from datetime import datetime, timedelta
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
from bluesnap.core.winrt_scanner import (
    deduplicate_scan_results,
    is_ble_rpa,
    strip_le_companion_prefix,
)
from bluesnap.models import (
    BatteryInfo,
    BatterySource,
    DeviceCategory,
    DeviceProtocol,
    DiscoveredDevice,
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


def test_ble_rpa_and_le_prefix_helpers() -> None:
    assert is_ble_rpa("5DB11E3502E6") is True
    assert is_ble_rpa("4FCAFA50AFC3") is True
    assert is_ble_rpa("001122334455") is False
    assert is_ble_rpa("C45566778899") is False

    assert strip_le_companion_prefix("LE-StudioHeadset") == "StudioHeadset"
    assert strip_le_companion_prefix("LE_WH-1000XM5") == "WH-1000XM5"
    assert strip_le_companion_prefix("LE-P-QC Earbuds") == "QC Earbuds"
    assert strip_le_companion_prefix("BLE-Mouse") == "Mouse"
    assert strip_le_companion_prefix("Lenovo Mouse") is None


def test_deduplicate_scan_results_collapses_rpas_and_paired_le_beacons() -> None:
    now = datetime.now()
    raw = [
        # 3 rotating BLE RPAs for an already-paired headset -> should all be hidden
        DiscoveredDevice(
            address="5D0000000001", name="LE-PairedBuds", protocol=DeviceProtocol.BLE,
            rssi=-35, last_seen=now,
        ),
        DiscoveredDevice(
            address="550000000002", name="LE-PairedBuds", protocol=DeviceProtocol.BLE,
            rssi=-36, last_seen=now,
        ),
        # 3 rotating BLE RPAs for an unpaired BLE device -> collapse to 1 (freshest strongest)
        DiscoveredDevice(
            address="4F0000000001", name="LE-StudioEarbuds", protocol=DeviceProtocol.BLE,
            rssi=-32, last_seen=now - timedelta(seconds=10),  # stale RPA
        ),
        DiscoveredDevice(
            address="5A0000000002", name="LE-StudioEarbuds", protocol=DeviceProtocol.BLE,
            rssi=-38, last_seen=now, device_id="aep-fresh-strong",
        ),
        DiscoveredDevice(
            address="6B0000000003", name="LE-StudioEarbuds", protocol=DeviceProtocol.BLE,
            rssi=-50, last_seen=now,
        ),
        # Dual-mode headset: Classic + LE shadow -> merge into 1 DUAL entry keeping Classic MAC
        DiscoveredDevice(
            address="001122334455", name="Studio Cans", protocol=DeviceProtocol.CLASSIC,
            rssi=None, device_id="classic-aep-id", last_seen=now,
        ),
        DiscoveredDevice(
            address="5E0000000099", name="LE-Studio Cans", protocol=DeviceProtocol.BLE,
            rssi=-40, last_seen=now,
        ),
        # Two genuinely separate Classic speakers with public MACs -> both kept
        DiscoveredDevice(
            address="001122000001", name="JBL Flip", protocol=DeviceProtocol.CLASSIC,
            rssi=-45, last_seen=now,
        ),
        DiscoveredDevice(
            address="001122000002", name="JBL Flip", protocol=DeviceProtocol.CLASSIC,
            rssi=-60, last_seen=now,
        ),
    ]

    deduped = deduplicate_scan_results(raw, paired_names={"PairedBuds"})
    names = [d.name for d in deduped]
    assert "LE-PairedBuds" not in names
    assert names.count("LE-StudioEarbuds") == 1
    assert names.count("Studio Cans") == 1
    assert "LE-Studio Cans" not in names
    assert names.count("JBL Flip") == 2

    studio_eb = next(d for d in deduped if d.name == "LE-StudioEarbuds")
    assert studio_eb.address == "5A0000000002"

    studio_cans = next(d for d in deduped if d.name == "Studio Cans")
    assert studio_cans.address == "001122334455"
    assert studio_cans.protocol == DeviceProtocol.DUAL
    assert studio_cans.rssi == -40

    # Real non-LE devices should sort above LE- companion beacons
    assert names.index("Studio Cans") < names.index("LE-StudioEarbuds")
