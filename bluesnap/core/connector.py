"""Fast one-click Bluetooth connect / disconnect engine.

Strategy by device type:
1. Bluetooth Audio (A2DP/HFP):
   - Primary: Core Audio Kernel Streaming KSPROPSETID_BtAudio (ONESHOT_RECONNECT / DISCONNECT),
     matching ToothTray & Windows Settings speed without breaking service bindings.
   - Optional: Auto-switch Windows default audio output via IPolicyConfig once endpoint activates.
   - Fallback: Win32 BluetoothSetServiceState if driver endpoint is missing.
2. BLE-only devices:
   - Opens BluetoothLEDevice + GATT uncached discovery to actively establish BLE link,
     and cleanly closes held session on disconnect.
3. Classic non-audio (HID mouse/keyboard/controller):
   - Win32 BluetoothSetServiceState toggle.
"""

from __future__ import annotations

import asyncio

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothLEDevice

from bluesnap.core.win32_bluetooth import (
    enumerate_bt_audio_endpoints,
    ks_audio_connect_disconnect,
    set_default_audio_endpoint,
    toggle_classic_services,
)
from bluesnap.models import BluetoothDeviceInfo, DeviceProtocol, normalize_mac


class BluetoothConnector:
    """Handles fast connect & disconnect across Classic Audio, Classic HID, and BLE."""

    def __init__(self) -> None:
        # Active BLE handles kept open so user-initiated BLE connections stay alive
        self._ble_handles: dict[str, BluetoothLEDevice] = {}

    async def connect(
        self,
        device: BluetoothDeviceInfo,
        auto_switch_audio: bool = True,
    ) -> tuple[bool, str]:
        loop = asyncio.get_running_loop()
        mac = normalize_mac(device.address)

        # 1. Audio devices -> KS ONESHOT_RECONNECT (fastest, cleanest!)
        if device.is_audio or device.audio_endpoint_id:
            ok, msg = await loop.run_in_executor(None, ks_audio_connect_disconnect, mac, True)
            if ok:
                if auto_switch_audio:
                    await self._wait_and_switch_audio(mac, device.audio_endpoint_id)
                return True, "已发起秒连"
            # Fallback to Win32 service activation
            fb_ok = await loop.run_in_executor(None, toggle_classic_services, mac, True, True)
            if fb_ok:
                if auto_switch_audio:
                    await self._wait_and_switch_audio(mac, device.audio_endpoint_id)
                return True, "已通过蓝牙音频服务连接"
            return False, f"连接失败: {msg}"

        # 2. BLE devices -> WinRT BluetoothLEDevice uncached GATT open
        if device.protocol == DeviceProtocol.BLE:
            return await self._connect_ble(mac)

        # 3. Classic non-audio / dual fallback
        ok = await loop.run_in_executor(None, toggle_classic_services, mac, True, False)
        if ok:
            return True, "已发起连接"
        if device.protocol == DeviceProtocol.DUAL:
            return await self._connect_ble(mac)
        return False, "设备未响应连接请求，请确认设备已开机并在范围内"

    async def disconnect(self, device: BluetoothDeviceInfo) -> tuple[bool, str]:
        loop = asyncio.get_running_loop()
        mac = normalize_mac(device.address)

        # Release any held BLE handle
        held = self._ble_handles.pop(mac, None)
        if held is not None:
            try:
                held.close()
            except Exception:
                pass

        if device.is_audio or device.audio_endpoint_id:
            ok, msg = await loop.run_in_executor(None, ks_audio_connect_disconnect, mac, False)
            if ok:
                return True, "已断开连接"
            fb_ok = await loop.run_in_executor(None, toggle_classic_services, mac, False, True)
            return (True, "已断开蓝牙音频服务") if fb_ok else (False, f"断开失败: {msg}")

        if device.protocol == DeviceProtocol.BLE:
            return True, "已释放 BLE 连接会话"

        ok = await loop.run_in_executor(None, toggle_classic_services, mac, False, False)
        return (True, "已断开连接") if ok else (False, "该设备暂不支持主动断开")

    async def _connect_ble(self, mac: str) -> tuple[bool, str]:
        try:
            addr_int = int(mac, 16)
            ble_dev = await asyncio.wait_for(
                BluetoothLEDevice.from_bluetooth_address_async(addr_int),
                timeout=6.0,
            )
            if ble_dev is None:
                return False, "无法打开 BLE 设备句柄"
            res = await asyncio.wait_for(
                ble_dev.get_gatt_services_async(BluetoothCacheMode.UNCACHED),
                timeout=6.0,
            )
            # Keep handle alive while connected
            old = self._ble_handles.pop(mac, None)
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
            self._ble_handles[mac] = ble_dev
            if len(res.services) > 0:
                return True, "BLE 设备已连接"
            return True, "已发送 BLE 连接请求"
        except asyncio.TimeoutError:
            return False, "BLE 连接超时，请唤醒设备后重试"
        except Exception as exc:
            return False, f"BLE 连接失败: {exc}"

    async def _wait_and_switch_audio(self, mac: str, fallback_ep_id: str) -> None:
        loop = asyncio.get_running_loop()
        for _ in range(10):
            await asyncio.sleep(0.45)
            eps = await loop.run_in_executor(None, enumerate_bt_audio_endpoints)
            active = [e for e in eps if e.mac == mac and e.is_active]
            if active:
                a2dp = next((e for e in active if "0000110b" in e.adapter_device_id.lower()), active[0])
                await loop.run_in_executor(None, set_default_audio_endpoint, a2dp.endpoint_id)
                return
        if fallback_ep_id:
            await loop.run_in_executor(None, set_default_audio_endpoint, fallback_ep_id)

    def close_all(self) -> None:
        for handle in self._ble_handles.values():
            try:
                handle.close()
            except Exception:
                pass
        self._ble_handles.clear()
