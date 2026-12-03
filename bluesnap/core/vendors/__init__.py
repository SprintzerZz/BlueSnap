"""Unified registry dispatching RFCOMM & BLE vendor protocols across mainstream TWS brands."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from bluesnap.core.vendors.apple import parse_apple_continuity
from bluesnap.core.vendors.base import RfcommPool, VendorProtocol, VendorTelemetry, discover_rfcomm_uuids
from bluesnap.core.vendors.bose import BoseBmapProtocol
from bluesnap.core.vendors.huawei import HuaweiFreeBudsProtocol
from bluesnap.core.vendors.misc import (
    AnkerSoundcoreProtocol,
    parse_google_fast_pair_service_data,
    parse_xiaomi_ble_battery,
)
from bluesnap.core.vendors.samsung import SamsungGalaxyBudsProtocol
from bluesnap.core.vendors.sony import SonyMdrProtocol
from bluesnap.models import AncMode, BatteryInfo, BluetoothDeviceInfo, DeviceProtocol, normalize_mac


def parse_ble_vendor_advertisement(
    company_id: int | None = None,
    manufacturer_data: bytes = b"",
    service_data_map: dict[int, bytes] | None = None,
) -> BatteryInfo | None:
    """Parse vendor-specific BLE advertisements (Apple AirPods/Beats, Fast Pair, Xiaomi)."""
    if company_id is not None and manufacturer_data:
        apple = parse_apple_continuity(company_id, manufacturer_data)
        if apple is not None:
            return apple
        xiaomi = parse_xiaomi_ble_battery(company_id, manufacturer_data)
        if xiaomi is not None:
            return xiaomi

    if service_data_map:
        fp_raw = service_data_map.get(0xFE2C)
        if fp_raw:
            fp = parse_google_fast_pair_service_data(fp_raw)
            if fp is not None:
                return fp
    return None


@dataclass
class _Backoff:
    failures: int = 0
    next_retry_at: float = 0.0


class VendorProtocolRegistry:
    """Detects and executes vendor-specific RFCOMM protocols with caching & safe backoff."""

    def __init__(self) -> None:
        self._protocols: list[VendorProtocol] = [
            HuaweiFreeBudsProtocol(),
            BoseBmapProtocol(),
            SonyMdrProtocol(),
            SamsungGalaxyBudsProtocol(),
            AnkerSoundcoreProtocol(),
        ]
        self._by_key: dict[str, VendorProtocol] = {p.key: p for p in self._protocols}
        self._uuid_cache: dict[str, set[str]] = {}
        self._matched_protocol: dict[str, VendorProtocol | None] = {}
        self._telemetry_cache: dict[str, VendorTelemetry] = {}
        self._backoff: dict[str, _Backoff] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._pool = RfcommPool()

    def close_device(self, mac: str) -> None:
        self._pool.drop(mac)

    def close_all(self) -> None:
        self._pool.close_all()

    def _lock_for(self, mac: str) -> asyncio.Lock:
        norm = normalize_mac(mac)
        lock = self._locks.get(norm)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[norm] = lock
        return lock

    def reset_backoff(self) -> None:
        self._backoff.clear()

    def get_cached_telemetry(self, mac: str) -> VendorTelemetry | None:
        return self._telemetry_cache.get(normalize_mac(mac))

    async def resolve_protocol(self, device: BluetoothDeviceInfo) -> VendorProtocol | None:
        mac = normalize_mac(device.address)
        if mac in self._matched_protocol:
            return self._matched_protocol[mac]
        if device.protocol == DeviceProtocol.BLE and not device.is_audio:
            self._matched_protocol[mac] = None
            return None

        uuids = self._uuid_cache.get(mac)
        if uuids is None:
            uuids = await discover_rfcomm_uuids(mac)
            self._uuid_cache[mac] = uuids

        for proto in self._protocols:
            if proto.matches(device, uuids):
                self._matched_protocol[mac] = proto
                return proto

        self._matched_protocol[mac] = None
        return None

    async def probe_device(
        self,
        device: BluetoothDeviceInfo,
        force: bool = False,
    ) -> VendorTelemetry | None:
        """Query vendor RFCOMM telemetry for a connected Classic/Dual audio device."""
        mac = normalize_mac(device.address)
        proto = await self.resolve_protocol(device)
        if proto is None:
            return None

        # Even if disconnected, drop any stale RFCOMM socket & return known vendor metadata
        if not device.is_connected:
            self._pool.drop(mac)
            cached = self._telemetry_cache.get(mac)
            if cached is not None:
                return cached
            return VendorTelemetry(
                vendor_key=proto.key,
                vendor_label=proto.label,
                supports_anc=proto.supports_anc,
                supported_anc_modes=proto.supported_modes_for(device),
            )

        now = time.monotonic()
        bo = self._backoff.get(mac)
        if not force and bo and now < bo.next_retry_at:
            return self._telemetry_cache.get(mac)

        async with self._lock_for(mac):
            telemetry = await proto.query_telemetry(device, self._pool)
            if telemetry is not None:
                self._telemetry_cache[mac] = telemetry
                self._backoff.pop(mac, None)
                return telemetry
            else:
                state = self._backoff.setdefault(mac, _Backoff())
                state.failures += 1
                state.next_retry_at = now + min(180.0, 20.0 * (2 ** (state.failures - 1)))
                return self._telemetry_cache.get(mac) or VendorTelemetry(
                    vendor_key=proto.key,
                    vendor_label=proto.label,
                    supports_anc=proto.supports_anc,
                    supported_anc_modes=proto.supported_modes_for(device),
                )

    async def set_anc_mode(self, device: BluetoothDeviceInfo, mode: AncMode) -> tuple[bool, str]:
        mac = normalize_mac(device.address)
        proto = await self.resolve_protocol(device)
        if proto is None:
            return False, "当前设备不支持厂商降噪控制协议"
        async with self._lock_for(mac):
            ok, msg = await proto.set_anc_mode(device, mode, self._pool)
            if ok:
                cached = self._telemetry_cache.get(mac)
                if cached is not None:
                    cached.anc_mode = mode
                else:
                    self._telemetry_cache[mac] = VendorTelemetry(
                        vendor_key=proto.key,
                        vendor_label=proto.label,
                        anc_mode=mode,
                        supports_anc=proto.supports_anc,
                        supported_anc_modes=proto.supported_modes_for(device),
                    )
            return ok, msg
