//! Persistent RFCOMM pool supporting BOTH:
//! 1. Native Win32 Winsock AF_BTH direct channel sockets (e.g., Bose BMAP Channel 8 / 2)
//! 2. Native WinRT StreamSocket with dedicated background reader loop (never cancels LoadAsync!)

use crate::models::{mac_to_u64, normalize_mac};
use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Once};
use std::time::{Duration, Instant};
use tokio::sync::{mpsc, Mutex};
use windows::core::GUID;
use windows::Devices::Bluetooth::{BluetoothCacheMode, BluetoothDevice};
use windows::Networking::Sockets::StreamSocket;
use windows::Storage::Streams::{DataReader, DataWriter, InputStreamOptions};
use windows::Win32::Networking::WinSock::{
    closesocket, connect, recv, send, setsockopt, socket, WSAGetLastError, WSAStartup,
    INVALID_SOCKET, SEND_RECV_FLAGS, SOCKADDR, SOCKET, SOCK_STREAM, SOL_SOCKET, SO_RCVTIMEO,
    SO_SNDTIMEO, WSADATA, WSAETIMEDOUT,
};

const AF_BTH: i32 = 32;
const BTHPROTO_RFCOMM: i32 = 3;

#[repr(C, packed)]
struct SockAddrBth {
    address_family: u16,
    bt_addr: u64,
    service_class_id: GUID,
    port: u32,
}

static WSA_INIT: Once = Once::new();

fn ensure_wsa() {
    WSA_INIT.call_once(|| unsafe {
        let mut data = WSADATA::default();
        let _ = WSAStartup(0x0202, &mut data);
    });
}

// ---------------------------------------------------------------------------
// Unified RfcommSession enum (Winsock raw channel OR WinRT StreamSocket)
// ---------------------------------------------------------------------------

pub struct RfcommSession {
    kind: SessionKind,
    matched_uuid: String,
    connected: Arc<AtomicBool>,
}

enum SessionKind {
    Winsock(Mutex<SOCKET>),
    WinRT {
        writer: Mutex<DataWriter>,
        rx: Mutex<mpsc::UnboundedReceiver<Vec<u8>>>,
        socket: Mutex<Option<StreamSocket>>,
    },
}

// SAFETY: Winsock SOCKET handles and WinRT agile COM objects are safe to move across Tokio worker threads
// when guarded by Mutex.
unsafe impl Send for RfcommSession {}
unsafe impl Sync for RfcommSession {}

impl RfcommSession {
    pub fn is_connected(&self) -> bool {
        self.connected.load(Ordering::Acquire)
    }

    pub fn matched_uuid(&self) -> &str {
        &self.matched_uuid
    }

    /// Open a direct Winsock AF_BTH RFCOMM socket to the first reachable channel (e.g., Bose ch8 / ch2).
    async fn open_winsock(mac: String, channels: Vec<u32>) -> Result<Self, String> {
        let addr_u64 = mac_to_u64(&mac).ok_or_else(|| "Invalid MAC".to_string())?;
        let sock = tokio::task::spawn_blocking(move || -> Result<SOCKET, String> {
            ensure_wsa();
            let mut last_err = 0i32;
            for ch in &channels {
                unsafe {
                    let Ok(s) = socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM) else {
                        last_err = WSAGetLastError().0;
                        continue;
                    };
                    if s == INVALID_SOCKET {
                        last_err = WSAGetLastError().0;
                        continue;
                    }
                    let timeout_ms: u32 = 2500;
                    let to_bytes = timeout_ms.to_ne_bytes();
                    let _ = setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, Some(&to_bytes));
                    let _ = setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, Some(&to_bytes));

                    let sa = SockAddrBth {
                        address_family: AF_BTH as u16,
                        bt_addr: addr_u64,
                        service_class_id: GUID::zeroed(),
                        port: *ch,
                    };
                    let rc = connect(
                        s,
                        &sa as *const SockAddrBth as *const SOCKADDR,
                        std::mem::size_of::<SockAddrBth>() as i32,
                    );
                    if rc == 0 {
                        return Ok(s);
                    }
                    last_err = WSAGetLastError().0;
                    let _ = closesocket(s);
                }
            }
            Err(format!(
                "Winsock RFCOMM connect failed (channels={:?}, WSAError={})",
                channels, last_err
            ))
        })
        .await
        .map_err(|e| e.to_string())??;

        Ok(Self {
            kind: SessionKind::Winsock(Mutex::new(sock)),
            matched_uuid: String::new(),
            connected: Arc::new(AtomicBool::new(true)),
        })
    }

    /// Open a WinRT RFCOMM StreamSocket with a dedicated background pump thread so LoadAsync is NEVER cancelled.
    async fn open_winrt(mac: String, candidate_uuids: Vec<String>) -> Result<Self, String> {
        let addr_u64 = mac_to_u64(&mac).ok_or_else(|| "Invalid MAC".to_string())?;
        let candidates_low: Vec<String> = candidate_uuids
            .into_iter()
            .map(|u| u.to_ascii_lowercase())
            .collect();

        // Run WinRT RFCOMM open on a blocking thread with 2-attempt WSAEADDRINUSE retry
        let (sock, matched_uuid, writer, reader) = tokio::task::spawn_blocking(move || {
            let mut last_err = String::from("Cannot open WinRT RFCOMM session");
            for attempt in 0..2 {
                match open_winrt_sync(addr_u64, &candidates_low) {
                    Ok(res) => return Ok(res),
                    Err(e) => {
                        last_err = e;
                        if attempt == 0 && (last_err.contains("2740") || last_err.contains("80072740")) {
                            std::thread::sleep(Duration::from_millis(650));
                            continue;
                        }
                        break;
                    }
                }
            }
            Err(last_err)
        })
        .await
        .map_err(|e| e.to_string())??;

        let connected = Arc::new(AtomicBool::new(true));
        let (tx, rx) = mpsc::unbounded_channel::<Vec<u8>>();
        let pump_connected = connected.clone();

        // Dedicated background pump thread (never cancelled until socket closes)
        std::thread::spawn(move || {
            let _ = reader.SetInputStreamOptions(InputStreamOptions::Partial);
            while pump_connected.load(Ordering::Acquire) {
                let Ok(op) = reader.LoadAsync(512) else {
                    break;
                };
                let Ok(n) = op.get() else {
                    break;
                };
                if n == 0 {
                    break;
                }
                let mut chunk = vec![0u8; n as usize];
                if reader.ReadBytes(&mut chunk).is_err() {
                    break;
                }
                if tx.send(chunk).is_err() {
                    break;
                }
            }
            pump_connected.store(false, Ordering::Release);
            let _ = reader.DetachStream();
        });

        Ok(Self {
            kind: SessionKind::WinRT {
                writer: Mutex::new(writer),
                rx: Mutex::new(rx),
                socket: Mutex::new(Some(sock)),
            },
            matched_uuid,
            connected,
        })
    }

    pub async fn send(&self, payload: &[u8]) -> Result<(), String> {
        if !self.is_connected() {
            return Err("RFCOMM session is not connected".to_string());
        }
        match &self.kind {
            SessionKind::Winsock(sock_mtx) => {
                let s = *sock_mtx.lock().await;
                if s == INVALID_SOCKET {
                    self.connected.store(false, Ordering::Release);
                    return Err("Winsock RFCOMM closed".to_string());
                }
                let data = payload.to_vec();
                let conn = self.connected.clone();
                tokio::task::spawn_blocking(move || unsafe {
                    let sent = send(s, &data, SEND_RECV_FLAGS(0));
                    if sent <= 0 {
                        let err = WSAGetLastError().0;
                        conn.store(false, Ordering::Release);
                        return Err(format!("Winsock send failed (WSAError={})", err));
                    }
                    Ok(())
                })
                .await
                .map_err(|e| e.to_string())?
            }
            SessionKind::WinRT { writer, .. } => {
                let w = writer.lock().await.clone();
                let data = payload.to_vec();
                let conn = self.connected.clone();
                tokio::task::spawn_blocking(move || {
                    w.WriteBytes(&data).map_err(|e| {
                        conn.store(false, Ordering::Release);
                        e.to_string()
                    })?;
                    let op = w.StoreAsync().map_err(|e| {
                        conn.store(false, Ordering::Release);
                        e.to_string()
                    })?;
                    op.get().map_err(|e| {
                        conn.store(false, Ordering::Release);
                        e.to_string()
                    })?;
                    Ok(())
                })
                .await
                .map_err(|e| e.to_string())?
            }
        }
    }

    pub async fn drain(&self, total_timeout_ms: u64, idle_timeout_ms: u64) -> Vec<u8> {
        match &self.kind {
            SessionKind::Winsock(sock_mtx) => {
                let s = *sock_mtx.lock().await;
                if s == INVALID_SOCKET || !self.is_connected() {
                    return Vec::new();
                }
                let conn = self.connected.clone();
                tokio::task::spawn_blocking(move || {
                    let mut buf = Vec::new();
                    let deadline = Instant::now() + Duration::from_millis(total_timeout_ms);
                    let mut chunk = [0u8; 512];
                    while Instant::now() < deadline {
                        let rem_ms = deadline
                            .saturating_duration_since(Instant::now())
                            .as_millis() as u64;
                        if rem_ms == 0 {
                            break;
                        }
                        let slice_ms = rem_ms.min(idle_timeout_ms).max(40) as u32;
                        unsafe {
                            let to_bytes = slice_ms.to_ne_bytes();
                            let _ = setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, Some(&to_bytes));
                            let n = recv(s, &mut chunk, SEND_RECV_FLAGS(0));
                            if n > 0 {
                                buf.extend_from_slice(&chunk[..n as usize]);
                            } else if n == 0 {
                                conn.store(false, Ordering::Release);
                                break;
                            } else {
                                let err = WSAGetLastError();
                                if err == WSAETIMEDOUT {
                                    break;
                                }
                                conn.store(false, Ordering::Release);
                                break;
                            }
                        }
                    }
                    buf
                })
                .await
                .unwrap_or_default()
            }
            SessionKind::WinRT { rx, .. } => {
                let mut rx_guard = rx.lock().await;
                let mut buf = Vec::new();
                while let Ok(chunk) = rx_guard.try_recv() {
                    buf.extend_from_slice(&chunk);
                }
                let deadline = Instant::now() + Duration::from_millis(total_timeout_ms);
                loop {
                    let rem = deadline.saturating_duration_since(Instant::now());
                    if rem.is_zero() {
                        break;
                    }
                    let wait = rem.min(Duration::from_millis(idle_timeout_ms));
                    match tokio::time::timeout(wait, rx_guard.recv()).await {
                        Ok(Some(chunk)) => buf.extend_from_slice(&chunk),
                        Ok(None) => {
                            self.connected.store(false, Ordering::Release);
                            break;
                        }
                        Err(_) => break,
                    }
                }
                buf
            }
        }
    }

    pub async fn close(&self) {
        self.connected.store(false, Ordering::Release);
        match &self.kind {
            SessionKind::Winsock(sock_mtx) => {
                let mut guard = sock_mtx.lock().await;
                if *guard != INVALID_SOCKET {
                    unsafe {
                        let _ = closesocket(*guard);
                    }
                    *guard = INVALID_SOCKET;
                }
            }
            SessionKind::WinRT { writer, socket, .. } => {
                let _ = writer.lock().await.DetachStream();
                if let Some(s) = socket.lock().await.take() {
                    let _ = s.Close();
                }
            }
        }
    }
}

fn open_winrt_sync(
    addr_u64: u64,
    candidates_low: &[String],
) -> Result<(StreamSocket, String, DataWriter, DataReader), String> {
    let bt_dev = BluetoothDevice::FromBluetoothAddressAsync(addr_u64)
        .map_err(|e| e.to_string())?
        .get()
        .map_err(|e| e.to_string())?;

    let mut svc_res = bt_dev
        .GetRfcommServicesWithCacheModeAsync(BluetoothCacheMode::Cached)
        .map_err(|e| e.to_string())?
        .get()
        .map_err(|e| e.to_string())?;
    let mut services = svc_res.Services().map_err(|e| e.to_string())?;
    if services.Size().unwrap_or(0) == 0 {
        svc_res = bt_dev
            .GetRfcommServicesWithCacheModeAsync(BluetoothCacheMode::Uncached)
            .map_err(|e| e.to_string())?
            .get()
            .map_err(|e| e.to_string())?;
        services = svc_res.Services().map_err(|e| e.to_string())?;
    }

    let mut chosen = None;
    let mut matched_uuid = String::new();
    let count = services.Size().unwrap_or(0);
    for want in candidates_low {
        for i in 0..count {
            if let Ok(svc) = services.GetAt(i) {
                if let Ok(sid) = svc.ServiceId() {
                    if let Ok(guid) = sid.Uuid() {
                        let ustr = guid_to_lower(&guid);
                        if ustr == *want {
                            chosen = Some(svc);
                            matched_uuid = ustr;
                            break;
                        }
                    }
                }
            }
        }
        if chosen.is_some() {
            break;
        }
    }

    let svc = chosen.ok_or_else(|| "No matching RFCOMM UUID found".to_string())?;
    let host = svc.ConnectionHostName().map_err(|e| e.to_string())?;
    let svc_name = svc.ConnectionServiceName().map_err(|e| e.to_string())?;

    let sock = StreamSocket::new().map_err(|e| e.to_string())?;
    sock.ConnectAsync(&host, &svc_name)
        .map_err(|e| e.to_string())?
        .get()
        .map_err(|e| e.to_string())?;

    let out_stream = sock.OutputStream().map_err(|e| e.to_string())?;
    let in_stream = sock.InputStream().map_err(|e| e.to_string())?;
    let writer = DataWriter::CreateDataWriter(&out_stream).map_err(|e| e.to_string())?;
    let reader = DataReader::CreateDataReader(&in_stream).map_err(|e| e.to_string())?;

    let _ = svc.Close();
    let _ = bt_dev.Close();

    Ok((sock, matched_uuid, writer, reader))
}

fn guid_to_lower(g: &GUID) -> String {
    format!(
        "{:08x}-{:04x}-{:04x}-{:02x}{:02x}-{:02x}{:02x}{:02x}{:02x}{:02x}{:02x}",
        g.data1,
        g.data2,
        g.data3,
        g.data4[0],
        g.data4[1],
        g.data4[2],
        g.data4[3],
        g.data4[4],
        g.data4[5],
        g.data4[6],
        g.data4[7],
    )
}

/// Quickly fetch cached RFCOMM service UUIDs for a paired Classic device.
pub async fn discover_rfcomm_uuids(mac: &str) -> HashSet<String> {
    let Some(addr_u64) = mac_to_u64(mac) else {
        return HashSet::new();
    };
    tokio::task::spawn_blocking(move || {
        let mut out = HashSet::new();
        let Ok(op) = BluetoothDevice::FromBluetoothAddressAsync(addr_u64) else {
            return out;
        };
        let Ok(dev) = op.get() else {
            return out;
        };
        if let Ok(svc_op) = dev.GetRfcommServicesWithCacheModeAsync(BluetoothCacheMode::Cached) {
            if let Ok(res) = svc_op.get() {
                if let Ok(svcs) = res.Services() {
                    for i in 0..svcs.Size().unwrap_or(0) {
                        if let Ok(s) = svcs.GetAt(i) {
                            if let Ok(sid) = s.ServiceId() {
                                if let Ok(g) = sid.Uuid() {
                                    out.insert(guid_to_lower(&g));
                                }
                            }
                            let _ = s.Close();
                        }
                    }
                }
            }
        }
        let _ = dev.Close();
        out
    })
    .await
    .unwrap_or_default()
}

pub struct RfcommPool {
    sessions: Mutex<HashMap<String, Arc<RfcommSession>>>,
}

impl RfcommPool {
    pub fn new() -> Self {
        Self {
            sessions: Mutex::new(HashMap::new()),
        }
    }

    pub async fn acquire(
        &self,
        mac: &str,
        candidate_uuids: &[&str],
        channels: &[u32],
    ) -> Result<Arc<RfcommSession>, String> {
        let norm = normalize_mac(mac);
        {
            let mut map = self.sessions.lock().await;
            if let Some(existing) = map.get(&norm) {
                if existing.is_connected() {
                    return Ok(existing.clone());
                }
                let stale = map.remove(&norm);
                drop(map);
                if let Some(s) = stale {
                    s.close().await;
                }
            }
        }

        // Prefer direct Winsock AF_BTH channels first when specified (e.g. Bose ch8 / ch2)
        if !channels.is_empty() {
            match RfcommSession::open_winsock(norm.clone(), channels.to_vec()).await {
                Ok(sess) => {
                    let arc = Arc::new(sess);
                    self.sessions.lock().await.insert(norm, arc.clone());
                    return Ok(arc);
                }
                Err(e) => {
                    if candidate_uuids.is_empty() {
                        return Err(e);
                    }
                }
            }
        }

        let uuids: Vec<String> = candidate_uuids.iter().map(|s| s.to_string()).collect();
        let sess = RfcommSession::open_winrt(norm.clone(), uuids).await?;
        let arc = Arc::new(sess);
        self.sessions.lock().await.insert(norm, arc.clone());
        Ok(arc)
    }

    pub async fn drop_device(&self, mac: &str) {
        let norm = normalize_mac(mac);
        let removed = self.sessions.lock().await.remove(&norm);
        if let Some(s) = removed {
            s.close().await;
        }
    }

    pub async fn close_all(&self) {
        let all: Vec<Arc<RfcommSession>> = self
            .sessions
            .lock()
            .await
            .drain()
            .map(|(_, v)| v)
            .collect();
        for s in all {
            s.close().await;
        }
    }
}
