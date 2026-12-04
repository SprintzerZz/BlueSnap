"""Fast dual-stack Windows Bluetooth enumeration, live watchers, streaming scan, and pairing."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

import winrt.system as ws
from winrt.windows.devices.bluetooth import BluetoothDevice, BluetoothLEDevice
from winrt.windows.devices.bluetooth.advertisement import (
    BluetoothLEAdvertisementReceivedEventArgs,
    BluetoothLEAdvertisementWatcher,
    BluetoothLEScanningMode,
)
from winrt.windows.devices.enumeration import (
    DeviceInformation,
    DeviceInformationKind,
    DeviceInformationUpdate,
    DevicePairingKinds,
    DevicePairingRequestedEventArgs,
    DevicePairingResultStatus,
    DeviceUnpairingResultStatus,
    DeviceWatcher,
    DeviceWatcherStatus,
)
from winrt.windows.devices.radios import Radio, RadioKind, RadioState
from winrt.windows.foundation import IPropertyValue
from winrt.windows.storage.streams import DataReader

from bluesnap.core.vendors import parse_ble_vendor_advertisement
from bluesnap.core.win32_bluetooth import (
    enum_win32_classic_devices,
    enumerate_bt_audio_endpoints,
    extract_mac_from_id,
)
from bluesnap.models import (
    BluetoothDeviceInfo,
    ConnectionState,
    DeviceProtocol,
    DiscoveredDevice,
    infer_category,
    normalize_mac,
)

CLASSIC_PROTOCOL_ID = "{E0CBF06C-CD8B-4647-BB8A-263B43F0F974}"
BLE_PROTOCOL_ID = "{BB7BB05E-5972-42B5-94FC-76EAA7084D49}"

AEP_PROPS = [
    "System.Devices.Aep.DeviceAddress",
    "System.Devices.Aep.IsConnected",
    "System.Devices.Aep.IsPaired",
    "System.Devices.Aep.Category",
    "System.Devices.Aep.SignalStrength",
    "System.Devices.Aep.Bluetooth.Le.IsConnectable",
]


def _prop_bool(props: Any, key: str, default: bool = False) -> bool:
    try:
        if props is not None and props.has_key(key):
            val = props.lookup(key)
            if val is not None:
                if isinstance(val, bool):
                    return val
                return bool(ws.unbox_boolean(val))
    except Exception:
        pass
    return default


def _prop_str(props: Any, key: str, default: str = "") -> str:
    try:
        if props is not None and props.has_key(key):
            val = props.lookup(key)
            if val is not None:
                if isinstance(val, str):
                    return val
                return str(ws.unbox_string(val))
    except Exception:
        pass
    return default


def _prop_int(props: Any, key: str, default: int | None = None) -> int | None:
    try:
        if props is not None and props.has_key(key):
            val = props.lookup(key)
            if val is not None:
                if isinstance(val, int):
                    return val
                try:
                    return int(ws.unbox_int32(val))
                except Exception:
                    return int(ws.unbox_int16(val))
    except Exception:
        pass
    return default


def _prop_str_list(props: Any, key: str) -> list[str]:
    try:
        if props is not None and props.has_key(key):
            val = props.lookup(key)
            if val is not None:
                pv = val.as_(IPropertyValue)
                return list(pv.get_string_array())
    except Exception:
        pass
    return []


def _mac_from_aep(dev_info: DeviceInformation) -> str | None:
    addr = _prop_str(dev_info.properties, "System.Devices.Aep.DeviceAddress")
    if addr:
        norm = normalize_mac(addr)
        if len(norm) == 12:
            return norm
    return extract_mac_from_id(dev_info.id)


async def get_bluetooth_radio() -> Radio | None:
    try:
        radios = await Radio.get_radios_async()
        for r in radios:
            if r.kind == RadioKind.BLUETOOTH:
                return r
    except Exception:
        pass
    return None


async def get_bluetooth_radio_on() -> bool | None:
    radio = await get_bluetooth_radio()
    if radio is None:
        return None
    return radio.state == RadioState.ON


async def set_bluetooth_radio_on(enabled: bool) -> bool:
    radio = await get_bluetooth_radio()
    if radio is None:
        return False
    target = RadioState.ON if enabled else RadioState.OFF
    try:
        await radio.set_state_async(target)
        return True
    except Exception:
        return False


async def fetch_paired_devices() -> list[BluetoothDeviceInfo]:
    """Fetch all paired Classic & BLE devices in parallel (~40-80ms, zero inquiry lag)."""
    loop = asyncio.get_running_loop()

    classic_aqs = BluetoothDevice.get_device_selector_from_pairing_state(True)
    ble_aqs = BluetoothLEDevice.get_device_selector_from_pairing_state(True)

    win32_classic_fut = loop.run_in_executor(None, enum_win32_classic_devices, False, 1)
    audio_eps_fut = loop.run_in_executor(None, enumerate_bt_audio_endpoints)
    winrt_classic_fut = DeviceInformation.find_all_async(classic_aqs, AEP_PROPS)
    winrt_ble_fut = DeviceInformation.find_all_async(ble_aqs, AEP_PROPS)

    win32_classic, audio_eps, winrt_classic, winrt_ble = await asyncio.gather(
        win32_classic_fut,
        audio_eps_fut,
        winrt_classic_fut,
        winrt_ble_fut,
        return_exceptions=True,
    )

    audio_by_mac = {}
    if isinstance(audio_eps, list):
        for ep in audio_eps:
            # Prefer A2DP endpoint (UUID 0000110B) for display & default audio switch
            prev = audio_by_mac.get(ep.mac)
            if prev is None or "0000110b" in ep.adapter_device_id.lower():
                audio_by_mac[ep.mac] = ep

    devices: dict[str, BluetoothDeviceInfo] = {}

    # 1. Seed from Win32 Classic cache (gives CoD and fast connected flag)
    if isinstance(win32_classic, list):
        for rec in win32_classic:
            if not (rec.remembered or rec.authenticated or rec.connected):
                continue
            ep = audio_by_mac.get(rec.mac)
            is_audio = ep is not None or (((rec.cod >> 8) & 0x1F) == 0x04)
            is_conn = rec.connected or (ep.is_active if ep else False)
            devices[rec.mac] = BluetoothDeviceInfo(
                address=rec.mac,
                name=rec.name.strip() or rec.mac,
                protocol=DeviceProtocol.CLASSIC,
                category=infer_category(rec.name, is_audio=is_audio, cod=rec.cod),
                state=ConnectionState.CONNECTED if is_conn else ConnectionState.DISCONNECTED,
                is_paired=True,
                is_audio=is_audio,
                audio_endpoint_id=ep.endpoint_id if ep else "",
            )

    # 2. Enrich with WinRT Classic AEP IDs (for pairing/unpairing + accurate IsConnected)
    if not isinstance(winrt_classic, BaseException):
        for di in winrt_classic:
            mac = _mac_from_aep(di)
            if not mac:
                continue
            is_conn = _prop_bool(di.properties, "System.Devices.Aep.IsConnected", False)
            cats = _prop_str_list(di.properties, "System.Devices.Aep.Category")
            ep = audio_by_mac.get(mac)
            if ep and ep.is_active:
                is_conn = True
            existing = devices.get(mac)
            if existing:
                existing.device_id = di.id
                if di.name and (not existing.name or existing.name == mac):
                    existing.name = di.name
                existing.category = infer_category(
                    existing.name, is_audio=existing.is_audio, aep_categories=cats
                )
                if is_conn:
                    existing.state = ConnectionState.CONNECTED
            else:
                name = (di.name or "").strip() or mac
                is_audio = ep is not None or any("audio" in c.lower() for c in cats)
                devices[mac] = BluetoothDeviceInfo(
                    address=mac,
                    name=name,
                    protocol=DeviceProtocol.CLASSIC,
                    category=infer_category(name, is_audio=is_audio, aep_categories=cats),
                    state=ConnectionState.CONNECTED if is_conn else ConnectionState.DISCONNECTED,
                    is_paired=True,
                    is_audio=is_audio,
                    device_id=di.id,
                    audio_endpoint_id=ep.endpoint_id if ep else "",
                )

    # 3. Merge paired BLE devices (mark DUAL if also Classic)
    if not isinstance(winrt_ble, BaseException):
        for di in winrt_ble:
            mac = _mac_from_aep(di)
            if not mac:
                continue
            is_conn = _prop_bool(di.properties, "System.Devices.Aep.IsConnected", False)
            cats = _prop_str_list(di.properties, "System.Devices.Aep.Category")
            existing = devices.get(mac)
            if existing:
                existing.protocol = DeviceProtocol.DUAL
                existing.ble_device_id = di.id
                if is_conn:
                    existing.state = ConnectionState.CONNECTED
            else:
                name = (di.name or "").strip() or mac
                devices[mac] = BluetoothDeviceInfo(
                    address=mac,
                    name=name,
                    protocol=DeviceProtocol.BLE,
                    category=infer_category(name, is_audio=False, aep_categories=cats),
                    state=ConnectionState.CONNECTED if is_conn else ConnectionState.DISCONNECTED,
                    is_paired=True,
                    is_audio=False,
                    device_id=di.id,
                    ble_device_id=di.id,
                )

    return list(devices.values())


class PairedStateWatcher:
    """Real-time WinRT DeviceWatcher for instant connect/disconnect/pair event notifications."""

    def __init__(self, loop: asyncio.AbstractEventLoop, on_change: Callable[[], None]) -> None:
        self._loop = loop
        self._on_change = on_change
        self._watchers: list[DeviceWatcher] = []
        self._debounce_handle: asyncio.TimerHandle | None = None

    def _schedule_notify(self, *_args: Any) -> None:
        def _arm() -> None:
            if self._debounce_handle is not None:
                self._debounce_handle.cancel()
            self._debounce_handle = self._loop.call_later(0.35, self._on_change)

        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(_arm)

    def start(self) -> None:
        if self._watchers:
            return
        for aqs in (
            BluetoothDevice.get_device_selector_from_pairing_state(True),
            BluetoothLEDevice.get_device_selector_from_pairing_state(True),
        ):
            try:
                watcher = DeviceInformation.create_watcher(
                    aqs,
                    ["System.Devices.Aep.IsConnected", "System.Devices.Aep.IsPaired"],
                )
                watcher.add_added(self._schedule_notify)
                watcher.add_updated(self._schedule_notify)
                watcher.add_removed(self._schedule_notify)
                watcher.start()
                self._watchers.append(watcher)
            except Exception:
                continue

    def stop(self) -> None:
        for w in self._watchers:
            try:
                if w.status in (DeviceWatcherStatus.STARTED, DeviceWatcherStatus.ENUMERATION_COMPLETED):
                    w.stop()
            except Exception:
                pass
        self._watchers.clear()


def extract_ble_adv_payloads(
    args: BluetoothLEAdvertisementReceivedEventArgs,
) -> tuple[list[tuple[int, bytes]], dict[int, bytes]]:
    """Extract manufacturer data tuples and 16-bit Service Data (0x16) from a BLE advertisement."""
    mfr_list: list[tuple[int, bytes]] = []
    for section in args.advertisement.manufacturer_data:
        buf = section.data
        if buf is not None and buf.length > 0:
            reader = DataReader.from_buffer(buf)
            raw = bytes(reader.read_byte() for _ in range(buf.length))
            mfr_list.append((int(section.company_id), raw))

    svc_data: dict[int, bytes] = {}
    for sec in args.advertisement.data_sections:
        # AD Type 0x16 = Service Data - 16-bit UUID (first 2 bytes LE UUID + payload)
        if int(sec.data_type) == 0x16 and sec.data is not None and sec.data.length >= 3:
            reader = DataReader.from_buffer(sec.data)
            raw = bytes(reader.read_byte() for _ in range(sec.data.length))
            uuid16 = int.from_bytes(raw[:2], "little")
            svc_data[uuid16] = raw[2:]
    return mfr_list, svc_data


class PassiveVendorAdvListener:
    """Lightweight passive BLE listener capturing AirPods/Beats, Fast Pair & Xiaomi battery broadcasts."""

    def __init__(
        self,
        on_battery_adv: Callable[[str, int | None, bytes, dict[int, bytes]], None],
    ) -> None:
        self._on_battery_adv = on_battery_adv
        self._watcher: BluetoothLEAdvertisementWatcher | None = None

    def _on_received(
        self,
        _sender: BluetoothLEAdvertisementWatcher,
        args: BluetoothLEAdvertisementReceivedEventArgs,
    ) -> None:
        try:
            mac = normalize_mac(int(args.bluetooth_address))
            mfr_list, svc_data = extract_ble_adv_payloads(args)
            for company_id, raw in mfr_list:
                if company_id in (0x004C, 0x038F):
                    self._on_battery_adv(mac, company_id, raw, svc_data)
            if 0xFE2C in svc_data:
                self._on_battery_adv(mac, None, b"", svc_data)
        except Exception:
            pass

    def start(self) -> None:
        if self._watcher is not None:
            return
        try:
            w = BluetoothLEAdvertisementWatcher()
            w.scanning_mode = BluetoothLEScanningMode.PASSIVE
            w.add_received(self._on_received)
            w.start()
            self._watcher = w
        except Exception:
            self._watcher = None

    def stop(self) -> None:
        if self._watcher is not None:
            try:
                self._watcher.stop()
            except Exception:
                pass
            self._watcher = None


_LE_COMPANION_PREFIX_RE = re.compile(r"^(?:le-p-|le[-_\s]|ble[-_\s])(.+)$", re.IGNORECASE)


def is_ble_rpa(mac: str) -> bool:
    """Return True if a 48-bit MAC is a BLE Resolvable Private Address (top two bits == 01)."""
    clean = normalize_mac(mac)
    if len(clean) != 12:
        return False
    try:
        msb = int(clean[:2], 16)
    except ValueError:
        return False
    return (msb & 0xC0) == 0x40


def strip_le_companion_prefix(name: str) -> str | None:
    """Strip common vendor BLE companion prefixes (LE-, LE_, LE-P-, BLE-) and return base name."""
    m = _LE_COMPANION_PREFIX_RE.match((name or "").strip())
    if not m:
        return None
    base = m.group(1).strip()
    return base or None


def deduplicate_scan_results(
    devices: list[DiscoveredDevice],
    paired_names: set[str] | None = None,
) -> list[DiscoveredDevice]:
    """Deduplicate rotating BLE RPAs, merge dual-mode LE shadows into Classic, and hide paired LE beacons.

    Prevents TWS earbuds (e.g. Bose / Sony / JBL) from showing 3+ identical entries under
    rotating random RPAs or companion `LE-<Name>` beacons for already-paired headsets.
    """
    paired_norm = {n.strip().casefold() for n in (paired_names or set()) if n and n.strip()}
    for n in list(paired_norm):
        stripped = strip_le_companion_prefix(n)
        if stripped:
            paired_norm.add(stripped.casefold())

    # 1. Drop BLE-only companion shadows whose base name is already paired
    filtered: list[DiscoveredDevice] = []
    for d in devices:
        if d.protocol == DeviceProtocol.BLE and not d.is_unnamed:
            base = strip_le_companion_prefix(d.name)
            if base and base.casefold() in paired_norm:
                continue
        filtered.append(d)

    # 2. Index named Classic / Dual devices so `LE-<Name>` BLE shadows merge into them
    classic_by_name: dict[str, DiscoveredDevice] = {}
    working: list[DiscoveredDevice] = []
    for d in filtered:
        cloned = replace(d)
        working.append(cloned)
        if not cloned.is_unnamed and cloned.protocol in (DeviceProtocol.CLASSIC, DeviceProtocol.DUAL):
            key = cloned.name.strip().casefold()
            prev = classic_by_name.get(key)
            if prev is None or (cloned.rssi or -120) > (prev.rssi or -120):
                classic_by_name[key] = cloned

    after_le_merge: list[DiscoveredDevice] = []
    for d in working:
        if d.protocol == DeviceProtocol.BLE and not d.is_unnamed:
            base = strip_le_companion_prefix(d.name)
            if base and base.casefold() in classic_by_name:
                target = classic_by_name[base.casefold()]
                target.protocol = DeviceProtocol.DUAL
                if target.rssi is None and d.rssi is not None:
                    target.rssi = d.rssi
                if target.battery_hint is None and d.battery_hint is not None:
                    target.battery_hint = d.battery_hint
                continue
        after_le_merge.append(d)

    # 3. Collapse duplicate named entries (rotating BLE RPAs, L+R buds, Classic+BLE same name)
    unnamed: list[DiscoveredDevice] = []
    named_groups: dict[str, list[DiscoveredDevice]] = {}
    for d in after_le_merge:
        if d.is_unnamed:
            unnamed.append(d)
        else:
            named_groups.setdefault(d.name.strip().casefold(), []).append(d)

    result: list[DiscoveredDevice] = []
    for group in named_groups.values():
        if len(group) == 1:
            result.append(group[0])
            continue

        # Keep distinct public-MAC Classic devices if NO BLE / RPA entry is involved
        has_ble_or_rpa = any(
            c.protocol == DeviceProtocol.BLE or is_ble_rpa(c.address) for c in group
        )
        if not has_ble_or_rpa:
            result.extend(group)
            continue

        newest_ts = max(c.last_seen for c in group)

        def _score(c: DiscoveredDevice) -> tuple[int, int, int, int, float]:
            proto_rank = 2 if c.protocol in (DeviceProtocol.CLASSIC, DeviceProtocol.DUAL) else 1
            fresh_rank = 1 if (proto_rank == 2 or (newest_ts - c.last_seen).total_seconds() <= 4.0) else 0
            aep_rank = 1 if c.device_id else 0
            rssi_rank = c.rssi if c.rssi is not None else -120
            return (proto_rank, fresh_rank, aep_rank, rssi_rank, c.last_seen.timestamp())

        winner = max(group, key=_score)
        if winner.protocol == DeviceProtocol.CLASSIC and any(
            c.protocol in (DeviceProtocol.BLE, DeviceProtocol.DUAL) for c in group
        ):
            winner.protocol = DeviceProtocol.DUAL
        if winner.rssi is None:
            rssis = [c.rssi for c in group if c.rssi is not None]
            if rssis:
                winner.rssi = max(rssis)
        if winner.battery_hint is None:
            for c in group:
                if c.battery_hint is not None:
                    winner.battery_hint = c.battery_hint
                    break
        result.append(winner)

    result.extend(unnamed)
    result.sort(
        key=lambda d: (
            1 if d.is_unnamed else 0,
            1 if (d.protocol == DeviceProtocol.BLE and strip_le_companion_prefix(d.name)) else 0,
            -(d.rssi if d.rssi is not None else -120),
            d.name.lower(),
        )
    )
    return result


class FastBluetoothScanner:
    """Parallel streaming scanner combining BLE Active Advertisement + Classic/BLE AEP Watchers.

    Unlike Windows Settings (which stalls until inquiry + SDP finishes), discovered devices
    stream into the UI in milliseconds sorted by RSSI signal strength.
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_results: Callable[[list[DiscoveredDevice]], None],
        on_battery_adv: Callable[[str, int | None, bytes, dict[int, bytes]], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        self._loop = loop
        self._on_results = on_results
        self._on_battery_adv = on_battery_adv
        self._on_finished = on_finished

        self._devices: dict[str, DiscoveredDevice] = {}
        self._paired_macs: set[str] = set()
        self._paired_names: set[str] = set()
        self._ble_adv_watcher: BluetoothLEAdvertisementWatcher | None = None
        self._aep_watchers: list[DeviceWatcher] = []
        self._running = False
        self._emit_pending = False
        self._stop_task: asyncio.Task[None] | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    def _request_emit(self) -> None:
        if self._emit_pending or self._loop.is_closed():
            return
        self._emit_pending = True

        def _do_emit() -> None:
            self._emit_pending = False
            ordered = deduplicate_scan_results(
                list(self._devices.values()),
                paired_names=self._paired_names,
            )
            self._on_results(ordered)

        self._loop.call_later(0.18, _do_emit)

    def _on_ble_adv(
        self,
        _sender: BluetoothLEAdvertisementWatcher,
        args: BluetoothLEAdvertisementReceivedEventArgs,
    ) -> None:
        try:
            mac = normalize_mac(int(args.bluetooth_address))
            rssi = int(args.raw_signal_strength_in_dbm)
            local_name = (args.advertisement.local_name or "").strip()
            is_connectable = bool(args.is_connectable)

            battery_hint = None
            mfr_id: int | None = None
            mfr_list, svc_data = extract_ble_adv_payloads(args)
            for company_id, raw in mfr_list:
                mfr_id = company_id
                if self._on_battery_adv is not None:
                    self._on_battery_adv(mac, company_id, raw, svc_data)
                parsed = parse_ble_vendor_advertisement(
                    company_id=company_id,
                    manufacturer_data=raw,
                    service_data_map=svc_data,
                )
                if parsed is not None:
                    battery_hint = parsed
            if battery_hint is None and svc_data:
                if self._on_battery_adv is not None:
                    self._on_battery_adv(mac, None, b"", svc_data)
                battery_hint = parse_ble_vendor_advertisement(service_data_map=svc_data)

            # Non-connectable BLE beacons (iBeacons, Find My, AirDrop, Nearby Share) cannot be paired
            if not is_connectable:
                return

            # Use detected exact Apple/Fast Pair model name when local_name is empty
            if not local_name and battery_hint is not None and battery_hint.model_hint:
                local_name = battery_hint.model_hint

            def _merge() -> None:
                if not self._running:
                    return
                if mac in self._paired_macs:
                    return
                existing = self._devices.get(mac)
                if existing is not None:
                    existing.rssi = rssi
                    existing.last_seen = datetime.now()
                    if local_name and existing.is_unnamed:
                        existing.name = local_name
                        existing.category = infer_category(local_name)
                    if battery_hint is not None:
                        existing.battery_hint = battery_hint
                    if mfr_id is not None:
                        existing.manufacturer_id = mfr_id
                else:
                    display_name = local_name or f"{mac[:2]}:{mac[2:4]}:{mac[4:6]}:{mac[6:8]}:{mac[8:10]}:{mac[10:12]}"
                    self._devices[mac] = DiscoveredDevice(
                        address=mac,
                        name=display_name,
                        protocol=DeviceProtocol.BLE,
                        rssi=rssi,
                        is_connectable=is_connectable,
                        is_paired=False,
                        category=infer_category(local_name),
                        battery_hint=battery_hint,
                        manufacturer_id=mfr_id,
                    )
                self._request_emit()

            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(_merge)
        except Exception:
            pass

    def _on_aep_added(self, protocol: DeviceProtocol, dev_info: DeviceInformation) -> None:
        try:
            mac = _mac_from_aep(dev_info)
            if not mac:
                return
            name = (dev_info.name or "").strip()
            rssi = _prop_int(dev_info.properties, "System.Devices.Aep.SignalStrength")
            is_paired = _prop_bool(dev_info.properties, "System.Devices.Aep.IsPaired", False)
            cats = _prop_str_list(dev_info.properties, "System.Devices.Aep.Category")
            dev_id = dev_info.id

            def _merge() -> None:
                if not self._running or is_paired or mac in self._paired_macs:
                    return
                existing = self._devices.get(mac)
                if existing is not None:
                    if not existing.device_id:
                        existing.device_id = dev_id
                    if name and (existing.is_unnamed or protocol == DeviceProtocol.CLASSIC):
                        existing.name = name
                        existing.category = infer_category(name, aep_categories=cats)
                    if existing.protocol != protocol:
                        existing.protocol = DeviceProtocol.DUAL
                    if rssi is not None:
                        existing.rssi = rssi
                    existing.last_seen = datetime.now()
                else:
                    display = name or f"{mac[:2]}:{mac[2:4]}:{mac[4:6]}:{mac[6:8]}:{mac[8:10]}:{mac[10:12]}"
                    self._devices[mac] = DiscoveredDevice(
                        address=mac,
                        name=display,
                        protocol=protocol,
                        rssi=rssi,
                        is_connectable=True,
                        is_paired=False,
                        device_id=dev_id,
                        category=infer_category(name, aep_categories=cats),
                    )
                self._request_emit()

            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(_merge)
        except Exception:
            pass

    def _on_aep_updated(self, _sender: DeviceWatcher, update: DeviceInformationUpdate) -> None:
        try:
            rssi = _prop_int(update.properties, "System.Devices.Aep.SignalStrength")
            if rssi is None:
                return
            dev_id = update.id

            def _update() -> None:
                if not self._running:
                    return
                for d in self._devices.values():
                    if d.device_id == dev_id:
                        d.rssi = rssi
                        d.last_seen = datetime.now()
                        self._request_emit()
                        break

            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(_update)
        except Exception:
            pass

    async def start(
        self,
        duration_seconds: int = 12,
        paired_macs: set[str] | None = None,
        paired_names: set[str] | None = None,
    ) -> None:
        self.stop()
        self._devices.clear()
        self._paired_macs = {m.upper() for m in (paired_macs or set())}
        self._paired_names = {n.strip() for n in (paired_names or set()) if n and n.strip()}
        self._running = True

        # 1. Start Active BLE Advertisement Watcher (milliseconds latency!)
        try:
            adv = BluetoothLEAdvertisementWatcher()
            adv.scanning_mode = BluetoothLEScanningMode.ACTIVE
            adv.add_received(self._on_ble_adv)
            adv.start()
            self._ble_adv_watcher = adv
        except Exception:
            self._ble_adv_watcher = None

        # 2. Start parallel Classic + BLE AEP Discovery Watchers (gives pairable DeviceInformation IDs)
        for proto, enum_proto in (
            (CLASSIC_PROTOCOL_ID, DeviceProtocol.CLASSIC),
            (BLE_PROTOCOL_ID, DeviceProtocol.BLE),
        ):
            aqs = (
                f'System.Devices.Aep.ProtocolId:="{proto}" '
                "AND System.Devices.Aep.IsPaired:=System.StructuredQueryType.Boolean#False"
            )
            try:
                watcher = DeviceInformation.create_watcher(
                    aqs, AEP_PROPS, DeviceInformationKind.ASSOCIATION_ENDPOINT
                )
                watcher.add_added(lambda _s, info, p=enum_proto: self._on_aep_added(p, info))
                watcher.add_updated(self._on_aep_updated)
                watcher.start()
                self._aep_watchers.append(watcher)
            except Exception:
                continue

        async def _auto_stop() -> None:
            try:
                await asyncio.sleep(max(3, duration_seconds))
                if self._running:
                    self.stop()
            except asyncio.CancelledError:
                pass

        self._stop_task = asyncio.create_task(_auto_stop())

    def stop(self) -> None:
        was_running = self._running
        self._running = False
        if self._stop_task and not self._stop_task.done():
            self._stop_task.cancel()
        self._stop_task = None

        if self._ble_adv_watcher is not None:
            try:
                self._ble_adv_watcher.stop()
            except Exception:
                pass
            self._ble_adv_watcher = None

        for w in self._aep_watchers:
            try:
                if w.status in (DeviceWatcherStatus.STARTED, DeviceWatcherStatus.ENUMERATION_COMPLETED):
                    w.stop()
            except Exception:
                pass
        self._aep_watchers.clear()

        if was_running and self._on_finished is not None:
            self._on_finished()


async def pair_discovered_device(device: DiscoveredDevice) -> tuple[bool, str]:
    """Pair a discovered Classic or BLE device via WinRT Custom Pairing."""
    dev_info: DeviceInformation | None = None

    if device.device_id:
        try:
            dev_info = await DeviceInformation.create_from_id_async(device.device_id)
        except Exception:
            dev_info = None

    # If discovered via BLE Advertisement before AEP watcher matched it, open via Bluetooth address
    if dev_info is None:
        addr_int = int(normalize_mac(device.address), 16)
        if device.protocol in (DeviceProtocol.BLE, DeviceProtocol.DUAL):
            ble_dev = await BluetoothLEDevice.from_bluetooth_address_async(addr_int)
            if ble_dev is not None:
                try:
                    dev_info = ble_dev.device_information
                finally:
                    ble_dev.close()
        if dev_info is None:
            bt_dev = await BluetoothDevice.from_bluetooth_address_async(addr_int)
            if bt_dev is not None:
                try:
                    dev_info = bt_dev.device_information
                finally:
                    bt_dev.close()

    if dev_info is None:
        return False, "无法定位目标设备的 Windows 配对句柄，请确保设备处于可发现配对模式"

    if dev_info.pairing.is_paired:
        return True, "设备已配对"

    custom = dev_info.pairing.custom

    def _on_pairing_requested(_sender: Any, args: DevicePairingRequestedEventArgs) -> None:
        try:
            if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
                args.accept_with_pin("0000")
            else:
                args.accept()
        except Exception:
            pass

    token = custom.add_pairing_requested(_on_pairing_requested)
    try:
        kinds = (
            DevicePairingKinds.CONFIRM_ONLY
            | DevicePairingKinds.CONFIRM_PIN_MATCH
            | DevicePairingKinds.PROVIDE_PIN
        )
        result = await asyncio.wait_for(custom.pair_async(kinds), timeout=20.0)
        if result.status in (
            DevicePairingResultStatus.PAIRED,
            DevicePairingResultStatus.ALREADY_PAIRED,
        ):
            return True, "配对成功"
        return False, f"配对失败 ({result.status.name})"
    except asyncio.TimeoutError:
        return False, "配对超时，请确认设备已进入配对模式"
    except Exception as exc:
        return False, f"配对异常: {exc}"
    finally:
        try:
            custom.remove_pairing_requested(token)
        except Exception:
            pass


async def unpair_device(device: BluetoothDeviceInfo) -> tuple[bool, str]:
    """Unpair a paired Bluetooth device via WinRT DeviceInformation.pairing."""
    ids = [i for i in (device.device_id, device.ble_device_id) if i]
    if not ids:
        return False, "缺少设备 WinRT 句柄"
    any_ok = False
    last_msg = "取消配对失败"
    for dev_id in ids:
        try:
            di = await DeviceInformation.create_from_id_async(dev_id)
            res = await di.pairing.unpair_async()
            if res.status in (
                DeviceUnpairingResultStatus.UNPAIRED,
                DeviceUnpairingResultStatus.ALREADY_UNPAIRED,
            ):
                any_ok = True
            else:
                last_msg = f"取消配对失败 ({res.status.name})"
        except Exception as exc:
            last_msg = str(exc)
    return (True, "已取消配对") if any_ok else (False, last_msg)
