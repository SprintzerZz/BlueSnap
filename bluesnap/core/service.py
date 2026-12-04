"""Qt-facing reactive coordinator orchestrating Bluetooth engine, scanner, connector, and battery monitor."""

from __future__ import annotations

import asyncio
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from bluesnap.config import ConfigStore
from bluesnap.core.async_bridge import AsyncBridge
from bluesnap.core.battery import BatteryMonitor
from bluesnap.core.connector import BluetoothConnector
from bluesnap.core.vendors.base import VendorTelemetry
from bluesnap.core.winrt_scanner import (
    FastBluetoothScanner,
    PairedStateWatcher,
    PassiveVendorAdvListener,
    fetch_paired_devices,
    get_bluetooth_radio_on,
    pair_discovered_device,
    set_bluetooth_radio_on,
    unpair_device,
)
from bluesnap.models import (
    AncMode,
    BatteryInfo,
    BluetoothDeviceInfo,
    ConnectionState,
    DiscoveredDevice,
)


class BlueSnapService(QObject):
    """Bridges background WinRT/Win32 async tasks to Qt signals on the GUI thread."""

    devices_updated = Signal(list)           # list[BluetoothDeviceInfo]
    scan_results_updated = Signal(list)      # list[DiscoveredDevice]
    scan_state_changed = Signal(bool)        # is_scanning
    radio_state_changed = Signal(object)     # bool | None
    status_message = Signal(str, bool)       # (message, is_error)
    low_battery_alert = Signal(str, int)     # (device_name, percentage)

    def __init__(self, config_store: ConfigStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config_store = config_store
        self.bridge = AsyncBridge()
        self.battery_monitor = BatteryMonitor()
        self.connector = BluetoothConnector()

        self._devices: dict[str, BluetoothDeviceInfo] = {}
        self._busy_macs: dict[str, ConnectionState] = {}
        self._low_battery_notified: set[str] = set()
        self._radio_on: bool | None = True

        self._watcher = PairedStateWatcher(
            self.bridge.loop,
            on_change=lambda: self.refresh_devices(allow_gatt=False),
        )
        self._passive_adv = PassiveVendorAdvListener(on_battery_adv=self._handle_battery_adv)
        self._scanner = FastBluetoothScanner(
            self.bridge.loop,
            on_results=self._handle_scan_results,
            on_battery_adv=self._handle_battery_adv,
            on_finished=self._on_scan_finished,
        )

        # Periodic battery poll timer (runs in background thread, never blocks UI)
        self._battery_timer = QTimer(self)
        self._battery_timer.timeout.connect(self.refresh_batteries)

    @property
    def devices(self) -> list[BluetoothDeviceInfo]:
        return self._sorted_devices()

    @property
    def is_scanning(self) -> bool:
        return self._scanner.is_running

    @property
    def radio_on(self) -> bool | None:
        return self._radio_on

    def start(self) -> None:
        self._watcher.start()
        self._passive_adv.start()
        self.refresh_devices(allow_gatt=True)
        self._update_poll_interval()

    def _update_poll_interval(self) -> None:
        secs = max(10, int(self.config_store.config.battery_poll_seconds))
        self._battery_timer.start(secs * 1000)

    def shutdown(self) -> None:
        self._battery_timer.stop()
        self._scanner.stop()
        self._passive_adv.stop()
        self._watcher.stop()
        self.battery_monitor.vendors.close_all()
        self.connector.close_all()
        self.bridge.shutdown()

    def on_power_resume(self) -> None:
        """Called when Windows resumes from sleep/hibernate."""
        self.battery_monitor.reset_backoff()
        # Give Bluetooth radio a brief moment to re-initialize after resume
        QTimer.singleShot(1500, lambda: self.refresh_devices(allow_gatt=True))
        QTimer.singleShot(5000, self.refresh_batteries)

    def _sorted_devices(self) -> list[BluetoothDeviceInfo]:
        pinned = self.config_store.config.pinned_addresses
        pin_rank = {addr: idx for idx, addr in enumerate(pinned)}

        def _key(d: BluetoothDeviceInfo):
            is_pin = d.address in pin_rank
            return (
                0 if is_pin else 1,
                pin_rank.get(d.address, 9999),
                0 if d.is_connected else (1 if d.state in (ConnectionState.CONNECTING, ConnectionState.DISCONNECTING) else 2),
                0 if d.is_audio else 1,
                d.name.lower(),
            )

        return sorted(self._devices.values(), key=_key)

    def _emit_devices(self) -> None:
        self.devices_updated.emit(self._sorted_devices())

    def _apply_telemetry(
        self,
        dev: BluetoothDeviceInfo,
        bat: BatteryInfo | None,
        telemetry: VendorTelemetry | None,
    ) -> None:
        if bat is not None:
            dev.battery = bat
            if bat.protocol_label and not dev.vendor_label:
                dev.vendor_label = bat.protocol_label
        if telemetry is not None:
            dev.vendor_protocol = telemetry.vendor_key
            dev.vendor_label = telemetry.vendor_label
            dev.supports_anc = telemetry.supports_anc
            if telemetry.supported_anc_modes:
                dev.supported_anc_modes = telemetry.supported_anc_modes
            if telemetry.anc_mode != AncMode.UNKNOWN:
                dev.anc_mode = telemetry.anc_mode

    def refresh_devices(self, allow_gatt: bool = True) -> None:
        async def _task():
            radio, paired = await asyncio.gather(
                get_bluetooth_radio_on(),
                fetch_paired_devices(),
            )
            batteries, telemetries = await self.battery_monitor.refresh_all(
                paired, allow_gatt_probe=allow_gatt, allow_vendor_probe=True
            )
            return radio, paired, batteries, telemetries

        def _on_done(
            result: tuple[
                bool | None,
                list[BluetoothDeviceInfo],
                dict[str, BatteryInfo],
                dict[str, VendorTelemetry],
            ]
        ) -> None:
            radio, paired, batteries, telemetries = result
            self._radio_on = radio
            self.radio_state_changed.emit(radio)

            new_map: dict[str, BluetoothDeviceInfo] = {}
            for dev in paired:
                if dev.address in self._busy_macs:
                    dev.state = self._busy_macs[dev.address]
                self._apply_telemetry(dev, batteries.get(dev.address), telemetries.get(dev.address))
                new_map[dev.address] = dev

            self._devices = new_map
            self._check_low_battery_alerts()
            self._emit_devices()

        self.bridge.submit(_task(), on_done=_on_done)

    def refresh_batteries(self) -> None:
        current = list(self._devices.values())
        if not current:
            return

        async def _task():
            return await self.battery_monitor.refresh_all(
                current, allow_gatt_probe=True, allow_vendor_probe=True
            )

        def _on_done(res: tuple[dict[str, BatteryInfo], dict[str, VendorTelemetry]]) -> None:
            batteries, telemetries = res
            changed = False
            for mac, dev in self._devices.items():
                bat = batteries.get(mac)
                tel = telemetries.get(mac)
                if bat is not None or tel is not None:
                    self._apply_telemetry(dev, bat, tel)
                    changed = True
            if changed:
                self._check_low_battery_alerts()
                self._emit_devices()

        self.bridge.submit(_task(), on_done=_on_done)

    def _check_low_battery_alerts(self) -> None:
        cfg = self.config_store.config
        if not cfg.low_battery_notify:
            return
        threshold = cfg.low_battery_threshold
        for dev in self._devices.values():
            if not dev.is_connected or dev.battery is None:
                continue
            lvl = dev.battery.primary_level
            if lvl is None:
                continue
            if lvl <= threshold and not dev.battery.is_charging:
                if dev.address not in self._low_battery_notified:
                    self._low_battery_notified.add(dev.address)
                    self.low_battery_alert.emit(dev.name, lvl)
            elif lvl >= threshold + 10 or dev.battery.is_charging:
                self._low_battery_notified.discard(dev.address)

    def toggle_radio(self, enabled: bool) -> None:
        async def _task():
            ok = await set_bluetooth_radio_on(enabled)
            await asyncio.sleep(0.5)
            state = await get_bluetooth_radio_on()
            return ok, state

        def _on_done(res: tuple[bool, bool | None]) -> None:
            ok, state = res
            self._radio_on = state
            self.radio_state_changed.emit(state)
            if ok:
                self.status_message.emit("蓝牙已开启" if enabled else "蓝牙已关闭", False)
                self.refresh_devices(allow_gatt=enabled)
            else:
                self.status_message.emit("切换蓝牙开关失败，请检查适配器状态", True)

        self.bridge.submit(_task(), on_done=_on_done)

    def toggle_connection(self, mac: str) -> None:
        dev = self._devices.get(mac.upper())
        if dev is None or mac.upper() in self._busy_macs:
            return

        connecting = not dev.is_connected
        self._busy_macs[dev.address] = (
            ConnectionState.CONNECTING if connecting else ConnectionState.DISCONNECTING
        )
        dev.state = self._busy_macs[dev.address]
        self._emit_devices()

        auto_switch = self.config_store.config.auto_switch_audio_output

        async def _task():
            if connecting:
                ok, msg = await self.connector.connect(dev, auto_switch_audio=auto_switch)
            else:
                self.battery_monitor.vendors.close_device(dev.address)
                ok, msg = await self.connector.disconnect(dev)
            await asyncio.sleep(0.9)
            return ok, msg

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            self._busy_macs.pop(dev.address, None)
            self.status_message.emit(f"{dev.name}: {msg}", not ok)
            self.refresh_devices(allow_gatt=True)
            # Secondary refresh to catch delayed HFP/PnP battery report after connect
            if ok and connecting:
                QTimer.singleShot(2200, lambda: self.refresh_devices(allow_gatt=True))

        def _on_err(exc: BaseException) -> None:
            self._busy_macs.pop(dev.address, None)
            self.status_message.emit(f"{dev.name}: 操作异常 ({exc})", True)
            self.refresh_devices(allow_gatt=False)

        self.bridge.submit(_task(), on_done=_on_done, on_error=_on_err)

    def set_anc_mode(self, mac: str, mode: AncMode) -> None:
        dev = self._devices.get(mac.upper())
        if dev is None or not dev.is_connected:
            return

        # Optimistic UI update for snappy feedback
        prev_mode = dev.anc_mode
        dev.anc_mode = mode
        self._emit_devices()

        async def _task():
            return await self.battery_monitor.vendors.set_anc_mode(dev, mode)

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            if not ok:
                dev.anc_mode = prev_mode
                self._emit_devices()
            self.status_message.emit(f"{dev.name}: {msg}", not ok)

        self.bridge.submit(_task(), on_done=_on_done)

    def start_scan(self) -> None:
        paired_macs = set(self._devices.keys())
        paired_names = {d.name for d in self._devices.values() if d.name}
        duration = self.config_store.config.scan_duration_seconds

        async def _task():
            self._passive_adv.stop()
            await self._scanner.start(
                duration_seconds=duration,
                paired_macs=paired_macs,
                paired_names=paired_names,
            )

        self.scan_state_changed.emit(True)
        self.bridge.submit(_task())

    def stop_scan(self) -> None:
        self.bridge.call_soon(self._scanner.stop)

    def _on_scan_finished(self) -> None:
        self.scan_state_changed.emit(False)
        self.bridge.call_soon(self._passive_adv.start)

    def _handle_scan_results(self, results: list[DiscoveredDevice]) -> None:
        self.scan_results_updated.emit(results)

    def _handle_battery_adv(
        self,
        mac: str,
        company_id: int | None,
        payload: bytes,
        service_data: dict[int, bytes],
    ) -> None:
        info = self.battery_monitor.record_advertisement(
            mac,
            company_id=company_id,
            payload=payload,
            service_data_map=service_data,
        )
        if info is not None and mac in self._devices:
            self._devices[mac].battery = info
            if info.protocol_label:
                self._devices[mac].vendor_label = info.protocol_label
            self._devices[mac].last_seen = datetime.now()
            self._emit_devices()

    def pair_device(self, candidate: DiscoveredDevice) -> None:
        self.status_message.emit(f"正在配对 {candidate.name}...", False)

        async def _task():
            return await pair_discovered_device(candidate)

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.status_message.emit(f"{candidate.name}: {msg}", not ok)
            if ok:
                self.refresh_devices(allow_gatt=True)

        self.bridge.submit(_task(), on_done=_on_done)

    def unpair_device(self, mac: str) -> None:
        dev = self._devices.get(mac.upper())
        if dev is None:
            return
        self.status_message.emit(f"正在移除 {dev.name}...", False)

        async def _task():
            return await unpair_device(dev)

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.status_message.emit(f"{dev.name}: {msg}", not ok)
            if ok:
                if dev.address in self.config_store.config.pinned_addresses:
                    self.config_store.config.pinned_addresses.remove(dev.address)
                    self.config_store.save()
                self.refresh_devices(allow_gatt=False)

        self.bridge.submit(_task(), on_done=_on_done)

    def toggle_pin(self, mac: str) -> None:
        self.config_store.config.toggle_pin(mac)
        self.config_store.save()
        self._emit_devices()

    def set_tray_target_device(self, mac: str) -> None:
        self.config_store.config.tray_device_address = mac.upper()
        self.config_store.save()
        self._emit_devices()

    def pick_tray_battery_device(self) -> BluetoothDeviceInfo | None:
        """Select the primary device to render on the taskbar tray icon."""
        devices = self._sorted_devices()
        target = self.config_store.config.tray_device_address
        if target:
            for d in devices:
                if d.address == target and d.battery and d.battery.primary_level is not None:
                    return d

        connected_with_bat = [
            d for d in devices if d.is_connected and d.battery and d.battery.primary_level is not None
        ]
        if not connected_with_bat:
            return None

        # Prefer pinned connected device; otherwise show the lowest-battery connected device
        pinned = set(self.config_store.config.pinned_addresses)
        for d in connected_with_bat:
            if d.address in pinned:
                return d
        return min(connected_with_bat, key=lambda d: d.battery.primary_level or 100)
