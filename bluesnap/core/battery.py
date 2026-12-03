"""Four-layer Bluetooth battery & vendor telemetry engine.

Layers (highest fidelity wins):
1. Vendor RFCOMM SPP protocols (Huawei FreeBuds, Bose BMAP, Sony MDR, Galaxy Buds, Soundcore)
   -> individual L/R/Case battery, charging flags, and live ANC mode!
2. BLE Vendor Advertisements (Apple AirPods/Beats 0x004C, Google Fast Pair 0xFE2C, Xiaomi 0x038F)
   -> zero-connection L/R/Case battery & model detection!
3. Win32 SetupAPI DEVPKEY_Bluetooth_Battery (~15ms)
   -> universal Classic HFP + HID + Win11 cached BLE fallback!
4. WinRT BLE GATT Battery Service (0x180F / 0x2A19) with exponential backoff
   -> live BLE peripheral fallback!
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattCharacteristicUuids,
    GattCommunicationStatus,
    GattServiceUuids,
)
from winrt.windows.storage.streams import DataReader

from bluesnap.core.vendors import VendorProtocolRegistry, parse_ble_vendor_advertisement
from bluesnap.core.vendors.apple import APPLE_COMPANY_ID, parse_apple_continuity
from bluesnap.core.vendors.base import VendorTelemetry
from bluesnap.core.win32_bluetooth import read_pnp_batteries
from bluesnap.models import (
    BatteryInfo,
    BatterySource,
    BluetoothDeviceInfo,
    DeviceProtocol,
    normalize_mac,
)

# Backwards-compatible re-export for existing callers/tests
parse_apple_airpods_advertisement = parse_apple_continuity


async def read_ble_gatt_battery(mac: str, timeout: float = 3.5) -> BatteryInfo | None:
    """Read standard BLE GATT Battery Level characteristic (0x180F / 0x2A19)."""
    addr_int = int(normalize_mac(mac), 16)

    async def _query() -> BatteryInfo | None:
        ble_dev = await BluetoothLEDevice.from_bluetooth_address_async(addr_int)
        if ble_dev is None:
            return None
        try:
            svc_res = await ble_dev.get_gatt_services_for_uuid_async(
                GattServiceUuids.battery,
                BluetoothCacheMode.CACHED,
            )
            if svc_res.status != GattCommunicationStatus.SUCCESS or len(svc_res.services) == 0:
                svc_res = await ble_dev.get_gatt_services_for_uuid_async(
                    GattServiceUuids.battery,
                    BluetoothCacheMode.UNCACHED,
                )
            if svc_res.status != GattCommunicationStatus.SUCCESS or len(svc_res.services) == 0:
                return None

            service = svc_res.services[0]
            try:
                char_res = await service.get_characteristics_for_uuid_async(
                    GattCharacteristicUuids.battery_level,
                    BluetoothCacheMode.CACHED,
                )
                if char_res.status != GattCommunicationStatus.SUCCESS or len(char_res.characteristics) == 0:
                    return None
                char = char_res.characteristics[0]
                read_res = await char.read_value_async(BluetoothCacheMode.UNCACHED)
                if read_res.status != GattCommunicationStatus.SUCCESS or read_res.value is None:
                    read_res = await char.read_value_async(BluetoothCacheMode.CACHED)
                if read_res.status != GattCommunicationStatus.SUCCESS or read_res.value is None:
                    return None
                if read_res.value.length < 1:
                    return None
                reader = DataReader.from_buffer(read_res.value)
                level = int(reader.read_byte())
                if 0 <= level <= 100:
                    return BatteryInfo(
                        level=level,
                        source=BatterySource.GATT,
                        protocol_label="BLE GATT",
                        updated_at=datetime.now(),
                    )
            finally:
                service.close()
        finally:
            ble_dev.close()
        return None

    try:
        return await asyncio.wait_for(_query(), timeout=timeout)
    except Exception:
        return None


@dataclass
class _BackoffState:
    failures: int = 0
    next_retry_at: float = 0.0


class BatteryMonitor:
    """Fuses Vendor RFCOMM, BLE Adv, PnP, and BLE GATT battery & ANC readings."""

    def __init__(self, vendor_registry: VendorProtocolRegistry | None = None) -> None:
        self.vendors = vendor_registry or VendorProtocolRegistry()
        self._cache: dict[str, BatteryInfo] = {}
        self._adv_cache: dict[str, BatteryInfo] = {}
        self._gatt_backoff: dict[str, _BackoffState] = {}

    def record_advertisement(
        self,
        mac: str,
        company_id: int | None = None,
        payload: bytes = b"",
        service_data_map: dict[int, bytes] | None = None,
    ) -> BatteryInfo | None:
        info = parse_ble_vendor_advertisement(
            company_id=company_id,
            manufacturer_data=payload,
            service_data_map=service_data_map,
        )
        if info is not None:
            norm = normalize_mac(mac)
            self._adv_cache[norm] = info
            # Prefer TWS detail over single-number PnP cache
            prev = self._cache.get(norm)
            if prev is None or prev.source != BatterySource.VENDOR_SPP or not prev.has_tws_detail:
                self._cache[norm] = info
        return info

    def reset_backoff(self) -> None:
        """Call on Windows power resume or manual refresh to immediately re-poll all devices."""
        self._gatt_backoff.clear()
        self.vendors.reset_backoff()

    def get_cached(self, mac: str) -> BatteryInfo | None:
        return self._cache.get(normalize_mac(mac))

    async def refresh_all(
        self,
        devices: list[BluetoothDeviceInfo],
        allow_gatt_probe: bool = True,
        allow_vendor_probe: bool = True,
    ) -> tuple[dict[str, BatteryInfo], dict[str, VendorTelemetry]]:
        """Refresh batteries and vendor telemetry across all four protocol layers."""
        now = time.monotonic()
        loop = asyncio.get_running_loop()

        # Layer 1 (Fast baseline): Win32 PnP DEVPKEY_Bluetooth_Battery (~15ms)
        pnp_fut = loop.run_in_executor(None, read_pnp_batteries)

        # Layer 0 (High fidelity): Parallel Vendor RFCOMM telemetry for audio/Classic devices
        vendor_tasks = (
            [self.vendors.probe_device(d) for d in devices]
            if allow_vendor_probe
            else []
        )

        pnp_entries = await pnp_fut
        vendor_results = (
            await asyncio.gather(*vendor_tasks, return_exceptions=True)
            if vendor_tasks
            else []
        )

        merged: dict[str, BatteryInfo] = {}
        telemetry_map: dict[str, VendorTelemetry] = {}

        # Populate PnP baseline
        for mac, entry in pnp_entries.items():
            info = BatteryInfo(
                level=entry.battery,
                source=BatterySource.PNP,
                protocol_label="PnP",
                updated_at=datetime.now(),
            )
            merged[mac] = info
            self._cache[mac] = info

        # Overlay fresh BLE Vendor Advertisements (Apple AirPods/Beats, Fast Pair, Xiaomi)
        for mac, adv_info in list(self._adv_cache.items()):
            age = (datetime.now() - adv_info.updated_at).total_seconds()
            if age <= 120.0:
                merged[mac] = adv_info
                self._cache[mac] = adv_info

        # Overlay Vendor RFCOMM telemetry (Huawei SPP, Bose BMAP, Sony MDR, Galaxy Buds, Soundcore)
        if allow_vendor_probe:
            for dev, res in zip(devices, vendor_results):
                if isinstance(res, VendorTelemetry):
                    telemetry_map[dev.address] = res
                    if res.battery is not None:
                        merged[dev.address] = res.battery
                        self._cache[dev.address] = res.battery

        # Layer 4 (BLE fallback): WinRT BLE GATT 0x180F for connected BLE devices missing battery
        if allow_gatt_probe:
            gatt_targets: list[str] = []
            for dev in devices:
                mac = dev.address
                if dev.protocol not in (DeviceProtocol.BLE, DeviceProtocol.DUAL):
                    continue
                if not dev.is_connected:
                    continue
                if mac in merged and merged[mac].has_tws_detail:
                    continue
                bo = self._gatt_backoff.get(mac)
                if bo and now < bo.next_retry_at:
                    continue
                if mac not in merged:
                    gatt_targets.append(mac)

            if gatt_targets:
                results = await asyncio.gather(
                    *(read_ble_gatt_battery(m) for m in gatt_targets),
                    return_exceptions=True,
                )
                for mac, res in zip(gatt_targets, results):
                    if isinstance(res, BatteryInfo):
                        merged[mac] = res
                        self._cache[mac] = res
                        self._gatt_backoff.pop(mac, None)
                    else:
                        bo = self._gatt_backoff.setdefault(mac, _BackoffState())
                        bo.failures += 1
                        delay = min(300.0, 15.0 * (2 ** (bo.failures - 1)))
                        bo.next_retry_at = now + delay

        # Preserve last known reading for devices still cached
        for dev in devices:
            if dev.address not in merged and dev.address in self._cache:
                merged[dev.address] = self._cache[dev.address]

        return merged, telemetry_map
