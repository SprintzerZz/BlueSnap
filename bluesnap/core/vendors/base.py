"""Base interfaces and persistent WinRT RFCOMM StreamSocket pool for vendor TWS protocols."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothDevice
from winrt.windows.networking.sockets import StreamSocket
from winrt.windows.storage.streams import DataReader, DataWriter, InputStreamOptions

from bluesnap.models import AncMode, BatteryInfo, BluetoothDeviceInfo, normalize_mac

WSAEADDRINUSE_HRESULTS = (-2147014848, 0x80072740)


@dataclass(slots=True)
class VendorTelemetry:
    """Structured telemetry returned by a vendor-specific RFCOMM or BLE protocol."""

    vendor_key: str
    vendor_label: str
    battery: BatteryInfo | None = None
    anc_mode: AncMode = AncMode.UNKNOWN
    supports_anc: bool = False
    supported_anc_modes: tuple[AncMode, ...] = (AncMode.ANC, AncMode.TRANSPARENCY, AncMode.OFF)
    model_hint: str = ""


class WinRTRfcommSession:
    """Reusable native Windows WinRT RFCOMM StreamSocket connection."""

    def __init__(self, mac: str, candidate_uuids: tuple[str, ...], connect_timeout: float = 3.5) -> None:
        self.mac = normalize_mac(mac)
        self.candidate_uuids = tuple(u.lower() for u in candidate_uuids)
        self.connect_timeout = connect_timeout

        self._device: BluetoothDevice | None = None
        self._service = None
        self._socket: StreamSocket | None = None
        self._writer: DataWriter | None = None
        self._reader: DataReader | None = None
        self._rx_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._reader_task: asyncio.Task[None] | None = None
        self.matched_uuid: str = ""
        self.connected: bool = False

    async def open(self) -> "WinRTRfcommSession":
        if self.connected and self._socket is not None:
            return self

        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                await self._open_once()
                self.connected = True
                return self
            except OSError as exc:
                self.close()
                last_exc = exc
                winerr = getattr(exc, "winerror", None)
                if attempt == 0 and winerr in WSAEADDRINUSE_HRESULTS:
                    # Wait briefly for Windows Bluetooth stack to finish tearing down prior socket
                    await asyncio.sleep(0.65)
                    continue
                raise
            except Exception as exc:
                self.close()
                last_exc = exc
                raise
        raise last_exc or ConnectionError(f"Cannot open RFCOMM session for {self.mac}")

    async def _open_once(self) -> None:
        addr_int = int(self.mac, 16)
        self._device = await asyncio.wait_for(
            BluetoothDevice.from_bluetooth_address_async(addr_int),
            timeout=self.connect_timeout,
        )
        if self._device is None:
            raise ConnectionError(f"Cannot open BluetoothDevice for {self.mac}")

        svc_res = await asyncio.wait_for(
            self._device.get_rfcomm_services_async(BluetoothCacheMode.CACHED),
            timeout=self.connect_timeout,
        )
        if len(svc_res.services) == 0:
            svc_res = await asyncio.wait_for(
                self._device.get_rfcomm_services_async(BluetoothCacheMode.UNCACHED),
                timeout=self.connect_timeout,
            )

        by_uuid = {str(s.service_id.uuid).lower(): s for s in svc_res.services}
        chosen = None
        for want in self.candidate_uuids:
            if want in by_uuid:
                chosen = by_uuid[want]
                self.matched_uuid = want
                break

        if chosen is None:
            raise ConnectionError(f"No matching RFCOMM UUID found on {self.mac}")

        self._service = chosen
        sock = StreamSocket()
        await asyncio.wait_for(
            sock.connect_async(chosen.connection_host_name, chosen.connection_service_name),
            timeout=self.connect_timeout,
        )
        self._socket = sock
        self._writer = DataWriter(sock.output_stream)
        self._reader = DataReader(sock.input_stream)
        self._reader.input_stream_options = InputStreamOptions.PARTIAL
        self._rx_queue = asyncio.Queue()
        self.connected = True
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        """Continuously pump bytes from WinRT DataReader without ever cancelling load_async."""
        try:
            while self.connected and self._reader is not None:
                n = await self._reader.load_async(512)
                if n == 0:
                    break
                chunk = bytes(self._reader.read_byte() for _ in range(n))
                self._rx_queue.put_nowait(chunk)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            self.connected = False

    async def __aenter__(self) -> "WinRTRfcommSession":
        return await self.open()

    async def __aexit__(self, *_exc) -> None:
        self.close()

    async def send(self, payload: bytes) -> None:
        if self._writer is None or not self.connected:
            raise ConnectionError("RFCOMM session is not connected")
        self._writer.write_bytes(payload)
        await asyncio.wait_for(self._writer.store_async(), timeout=2.0)

    async def read_some(self, max_bytes: int = 512, timeout: float = 0.8) -> bytes:
        _ = max_bytes
        if not self.connected and self._rx_queue.empty():
            raise ConnectionError("RFCOMM session is not connected")
        return await asyncio.wait_for(self._rx_queue.get(), timeout=timeout)

    async def drain(self, total_timeout: float = 1.2, idle_timeout: float = 0.35) -> bytes:
        """Read all available frames from the background RX queue until timeout elapses."""
        buf = bytearray()
        # Drain any already-buffered chunks immediately
        while not self._rx_queue.empty():
            try:
                buf.extend(self._rx_queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        deadline = asyncio.get_running_loop().time() + total_timeout
        while True:
            rem = deadline - asyncio.get_running_loop().time()
            if rem <= 0:
                break
            if not self.connected and self._rx_queue.empty():
                break
            try:
                chunk = await asyncio.wait_for(self._rx_queue.get(), timeout=min(idle_timeout, rem))
                if not chunk:
                    break
                buf.extend(chunk)
            except asyncio.TimeoutError:
                break
        return bytes(buf)

    def close(self) -> None:
        self.connected = False
        if self._reader_task is not None and not self._reader_task.done():
            self._reader_task.cancel()
        self._reader_task = None
        for obj in (self._writer, self._reader):
            if obj is not None:
                try:
                    obj.detach_stream()
                except Exception:
                    pass
        for obj in (self._socket, self._service, self._device):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
        self._writer = None
        self._reader = None
        self._socket = None
        self._service = None
        self._device = None


class RfcommPool:
    """Maintains one persistent RFCOMM socket per device MAC to eliminate WSAEADDRINUSE."""

    def __init__(self) -> None:
        self._sessions: dict[str, WinRTRfcommSession] = {}

    async def acquire(self, mac: str, candidate_uuids: tuple[str, ...]) -> WinRTRfcommSession:
        norm = normalize_mac(mac)
        existing = self._sessions.get(norm)
        if existing is not None and existing.connected:
            return existing
        if existing is not None:
            existing.close()
            self._sessions.pop(norm, None)

        sess = WinRTRfcommSession(norm, candidate_uuids)
        await sess.open()
        self._sessions[norm] = sess
        return sess

    def drop(self, mac: str) -> None:
        norm = normalize_mac(mac)
        sess = self._sessions.pop(norm, None)
        if sess is not None:
            sess.close()

    def close_all(self) -> None:
        for sess in list(self._sessions.values()):
            sess.close()
        self._sessions.clear()


async def discover_rfcomm_uuids(mac: str, timeout: float = 2.0) -> set[str]:
    """Quickly fetch cached RFCOMM service UUIDs for a paired Classic device."""
    try:
        dev = await asyncio.wait_for(
            BluetoothDevice.from_bluetooth_address_async(int(normalize_mac(mac), 16)),
            timeout=timeout,
        )
        if dev is None:
            return set()
        try:
            res = await asyncio.wait_for(
                dev.get_rfcomm_services_async(BluetoothCacheMode.CACHED),
                timeout=timeout,
            )
            return {str(s.service_id.uuid).lower() for s in res.services}
        finally:
            dev.close()
    except Exception:
        return set()


class VendorProtocol(ABC):
    """Abstract base for vendor-specific RFCOMM TWS/headphone protocols."""

    key: str = ""
    label: str = ""
    supports_anc: bool = False
    rfcomm_uuids: tuple[str, ...] = ()

    @abstractmethod
    def matches(self, device: BluetoothDeviceInfo, rfcomm_uuids: set[str]) -> bool:
        """Return True if this vendor protocol applies to `device`."""

    @abstractmethod
    async def query_telemetry(
        self,
        device: BluetoothDeviceInfo,
        pool: RfcommPool,
    ) -> VendorTelemetry | None:
        """Query live battery & ANC telemetry over a pooled RFCOMM socket."""

    def supported_modes_for(self, device: BluetoothDeviceInfo) -> tuple[AncMode, ...]:
        """Return ANC modes supported by this specific hardware model."""
        return (AncMode.ANC, AncMode.TRANSPARENCY, AncMode.OFF) if self.supports_anc else ()

    async def set_anc_mode(
        self,
        device: BluetoothDeviceInfo,
        mode: AncMode,
        pool: RfcommPool,
    ) -> tuple[bool, str]:
        """Switch device ANC / Transparency / Off mode if supported."""
        return False, f"{self.label} 暂不支持远程切换降噪模式"
