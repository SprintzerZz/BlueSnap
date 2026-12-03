"""Base interfaces and persistent WinRT RFCOMM StreamSocket pool for vendor TWS protocols."""

from __future__ import annotations

import asyncio
import ctypes
import time
from abc import ABC, abstractmethod
from ctypes import Structure, byref, c_char_p, c_int, c_ubyte, c_uint16, c_uint32, c_uint64, c_void_p, create_string_buffer, sizeof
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


# ---------------------------------------------------------------------------
# Native Win32 Winsock AF_BTH raw RFCOMM channel session (for non-SDP channels
# such as Bose BMAP Channel 8 / Channel 2)
# ---------------------------------------------------------------------------

AF_BTH = 32
SOCK_STREAM = 1
BTHPROTO_RFCOMM = 3
SOL_SOCKET = 0xFFFF
SO_SNDTIMEO = 0x1005
SO_RCVTIMEO = 0x1006
INVALID_SOCKET = ctypes.c_size_t(-1).value


class _BTH_GUID(Structure):
    _fields_ = [
        ("Data1", c_uint32),
        ("Data2", c_uint16),
        ("Data3", c_uint16),
        ("Data4", c_ubyte * 8),
    ]


class _SOCKADDR_BTH(Structure):
    _pack_ = 1
    _fields_ = [
        ("addressFamily", c_uint16),
        ("btAddr", c_uint64),
        ("serviceClassId", _BTH_GUID),
        ("port", c_uint32),
    ]


_ws2_initialized = False
try:
    _ws2 = ctypes.WinDLL("ws2_32.dll")
    _ws2.WSAStartup.argtypes = [c_uint16, c_void_p]
    _ws2.WSAStartup.restype = c_int
    _ws2.socket.argtypes = [c_int, c_int, c_int]
    _ws2.socket.restype = ctypes.c_size_t
    _ws2.connect.argtypes = [ctypes.c_size_t, c_void_p, c_int]
    _ws2.connect.restype = c_int
    _ws2.send.argtypes = [ctypes.c_size_t, c_char_p, c_int, c_int]
    _ws2.send.restype = c_int
    _ws2.recv.argtypes = [ctypes.c_size_t, c_char_p, c_int, c_int]
    _ws2.recv.restype = c_int
    _ws2.setsockopt.argtypes = [ctypes.c_size_t, c_int, c_int, c_void_p, c_int]
    _ws2.setsockopt.restype = c_int
    _ws2.closesocket.argtypes = [ctypes.c_size_t]
    _ws2.closesocket.restype = c_int
    _ws2.WSAGetLastError.argtypes = []
    _ws2.WSAGetLastError.restype = c_int
except OSError:
    _ws2 = None


def _ensure_wsa() -> None:
    global _ws2_initialized
    if _ws2 is not None and not _ws2_initialized:
        buf = create_string_buffer(512)
        _ws2.WSAStartup(0x0202, buf)
        _ws2_initialized = True


class WinsockRfcommSession:
    """Async-friendly persistent raw RFCOMM socket via ws2_32.dll AF_BTH."""

    def __init__(self, mac: str, channels: tuple[int, ...], connect_timeout_ms: int = 2500) -> None:
        self.mac = normalize_mac(mac)
        self.channels = channels
        self.connect_timeout_ms = connect_timeout_ms
        self._sock: int = INVALID_SOCKET
        self.connected: bool = False
        self.matched_channel: int = 0
        self.matched_uuid: str = ""

    def _open_sync(self) -> None:
        if _ws2 is None:
            raise ConnectionError("ws2_32.dll unavailable")
        _ensure_wsa()
        addr_int = int(self.mac, 16)
        last_err = 0
        for ch in self.channels:
            sock = _ws2.socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM)
            if sock == INVALID_SOCKET:
                last_err = _ws2.WSAGetLastError()
                continue
            to = c_uint32(self.connect_timeout_ms)
            _ws2.setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, byref(to), sizeof(to))
            _ws2.setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, byref(to), sizeof(to))
            sa = _SOCKADDR_BTH(addressFamily=AF_BTH, btAddr=addr_int, port=int(ch))
            rc = _ws2.connect(sock, byref(sa), sizeof(sa))
            if rc == 0:
                self._sock = sock
                self.matched_channel = ch
                self.connected = True
                return
            last_err = _ws2.WSAGetLastError()
            _ws2.closesocket(sock)
        raise ConnectionError(f"RFCOMM channel connect failed (channels={self.channels}, WSAError={last_err})")

    async def open(self) -> "WinsockRfcommSession":
        if self.connected and self._sock != INVALID_SOCKET:
            return self
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._open_sync)
        return self

    def _send_sync(self, payload: bytes) -> None:
        if not self.connected or self._sock == INVALID_SOCKET or _ws2 is None:
            raise ConnectionError("Winsock RFCOMM not connected")
        sent = _ws2.send(self._sock, payload, len(payload), 0)
        if sent <= 0:
            err = _ws2.WSAGetLastError()
            self.close()
            raise ConnectionError(f"Winsock RFCOMM send failed (WSAError={err})")

    async def send(self, payload: bytes) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._send_sync, payload)

    def _drain_sync(self, total_timeout: float, idle_timeout: float) -> bytes:
        if not self.connected or self._sock == INVALID_SOCKET or _ws2 is None:
            return b""
        buf = bytearray()
        deadline = time.monotonic() + total_timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            slice_ms = max(40, int(min(idle_timeout, rem) * 1000))
            to = c_uint32(slice_ms)
            _ws2.setsockopt(self._sock, SOL_SOCKET, SO_RCVTIMEO, byref(to), sizeof(to))
            chunk = create_string_buffer(512)
            n = _ws2.recv(self._sock, chunk, 512, 0)
            if n > 0:
                buf.extend(chunk.raw[:n])
            elif n == 0:
                self.close()
                break
            else:
                err = _ws2.WSAGetLastError()
                if err == 10060:  # WSAETIMEDOUT (normal idle end)
                    break
                self.close()
                break
        return bytes(buf)

    async def drain(self, total_timeout: float = 1.0, idle_timeout: float = 0.25) -> bytes:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._drain_sync, total_timeout, idle_timeout)

    def close(self) -> None:
        self.connected = False
        if self._sock != INVALID_SOCKET and _ws2 is not None:
            try:
                _ws2.closesocket(self._sock)
            except Exception:
                pass
        self._sock = INVALID_SOCKET


class RfcommPool:
    """Maintains one persistent RFCOMM socket (WinRT UUID or Winsock channel) per device MAC."""

    def __init__(self) -> None:
        self._sessions: dict[str, WinRTRfcommSession | WinsockRfcommSession] = {}

    async def acquire(
        self,
        mac: str,
        candidate_uuids: tuple[str, ...] = (),
        channels: tuple[int, ...] = (),
    ) -> WinRTRfcommSession | WinsockRfcommSession:
        norm = normalize_mac(mac)
        existing = self._sessions.get(norm)
        if existing is not None and existing.connected:
            return existing
        if existing is not None:
            existing.close()
            self._sessions.pop(norm, None)

        # Prefer direct Winsock RFCOMM channels first when specified (e.g. Bose ch 8 / ch 2)
        if channels:
            try:
                ws_sess = WinsockRfcommSession(norm, channels)
                await ws_sess.open()
                self._sessions[norm] = ws_sess
                return ws_sess
            except Exception:
                if not candidate_uuids:
                    raise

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
