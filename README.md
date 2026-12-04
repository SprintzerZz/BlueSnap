# BlueSnap

<p align="center">
  <strong>English</strong> · <a href="README_zh.md">简体中文</a>
</p>

<p align="center">
  <strong>Fast Windows 11 Bluetooth Tray Flyout · Multi-Protocol Battery Monitor & Native TWS ANC Control</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D4?logo=windows" alt="Windows 10/11"/>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+"/>
  <img src="https://img.shields.io/badge/UI-PySide6%20Fluent%20DWM-41CD52" alt="PySide6"/>
  <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License"/>
</p>

<p align="center">
  <img src="docs/preview.png" alt="BlueSnap Preview" width="420"/>
</p>

---

## Why BlueSnap?

Windows' built-in Bluetooth experience suffers from several daily frustrations:
- **Slow opening & scanning**: Windows Settings runs serial Classic Inquiry + SDP + name resolution, causing noticeable stalls.
- **Clunky switching**: Connecting or disconnecting headphones requires clicking three levels deep into *Settings → Bluetooth & devices*, and default audio output often fails to switch automatically.
- **Hidden & incomplete battery readings**: System PnP battery levels frequently go stale, TWS earbuds do not show **Left / Right / Charging Case** breakdown, and there is no native desktop toggle for ANC / Transparency modes.

**BlueSnap** solves these pain points directly via native Win32, Core Audio COM, and WinRT APIs in a snappy EarTrumpet-style system tray flyout.

### Key Features

- **<100ms Instant Open + Dual-Stack Streaming Scan**
  - Uses `IssueInquiry:=False` cached paired enumeration + real-time WinRT `DeviceWatcher` events to open the paired list instantaneously.
  - Parallel Active BLE Advertisement + Classic/BLE AEP discovery streams nearby devices in milliseconds sorted by RSSI, with one-click unnamed broadcast filtering and direct WinRT Custom Pairing.
- **One-Click Core Audio Kernel Streaming (KS) Connect**
  - Walks `IMMDeviceEnumerator` → `IDeviceTopology` → `IKsControl` to send `KSPROPSETID_BtAudio` (`KSPROPERTY_ONESHOT_RECONNECT` / `DISCONNECT`) straight to the Bluetooth audio driver—no Settings menus and no broken service bindings.
  - Automatically switches the Windows default playback endpoint via `IPolicyConfig` once the audio device connects.
- **4-Layer Battery Fusion + Dynamic Taskbar Ring Icon**
  - Priority fusion across: **Native Vendor RFCOMM Protocols** → **Passive BLE Vendor Advertisements** → **Win32 SetupAPI `DEVPKEY_Bluetooth_Battery` (~15ms)** → **WinRT BLE GATT `0x180F` (exponential backoff)**.
  - Renders a crisp high-DPI circular progress gauge + numeric percentage directly on the Windows taskbar icon, with low-battery desktop notifications and `WM_POWERBROADCAST` wake-from-sleep auto-refresh.
- **Persistent RFCOMM Connection Pool (`RfcommPool`)**
  - Maintains a single reusable WinRT `StreamSocket` per connected headset with a dedicated background reader task (`asyncio.Queue`), eliminating `WSAEADDRINUSE` port contention and timeout-induced socket teardown during rapid ANC toggles or periodic polling.
- **Native Windows 11 Fluent Look & Feel**
  - Opaque edge-to-edge frameless flyout using native Windows 11 DWM rounded corners (`DWMWA_WINDOW_CORNER_PREFERENCE`) and 1px hairline border (`DWMWA_BORDER_COLOR`) with zero frosted glass halo.
  - Supports Dark / Light / System themes, pinned favorite devices, right-click quick connect menu, and silent zero-console Windows startup (`HKCU\...\Run`).

---

## Supported Mainstream Headphone / TWS Vendor Protocols

| Brand / Ecosystem | Transport & Protocol | Capabilities |
| :--- | :--- | :--- |
| **Huawei / Honor** (FreeBuds 3/4/5/6, Pro series, 4i/5i/6i, SE, FreeClip) | WinRT RFCOMM SPP (`0x5A` + CRC16/XMODEM) | Left / Right / Case battery, charging flags, **one-click Balanced ANC / Light ANC / Transparency / Off** (auto-adapts open-fit vs. in-ear models) |
| **Bose** (QC35/45/Ultra, NC700, QC Earbuds, SoundLink) | WinRT RFCOMM BMAP (`DECA-FADE-...-DECACAFF`) | Accurate battery reading, legacy QC35 ANR & modern NC700/QC Ultra CNC **one-click ANC switching** |
| **Sony** (WH/WF-1000XM3/4/5, LinkBuds, WH-CH, ULT WEAR) | WinRT RFCOMM MDR v1 & v2 (`0x3E..0x3C`) | Single / Left+Right+Case battery & charging flags, **one-click ANC / Ambient / Off** |
| **Apple & Beats** (AirPods 1/2/3/4/Pro 1/2/Max, 20+ Beats models) | Passive BLE Continuity (`0x004C / 0x07`) | Zero-connection exact model detection, Left / Right / Case battery & charging badges |
| **Samsung** (Galaxy Buds / Buds+ / Live / Pro / Buds2 / FE / Buds3) | WinRT RFCOMM SPP (`0xFD..0xDD` + CRC16) | Left / Right / Case battery, **one-click ANC / Ambient / Off** |
| **Anker Soundcore** (Q30/Q35/Q45, Space One, Liberty, Life P3) | WinRT RFCOMM SPP (`0x08 0xEE`) | Battery level & **one-click ANC / Transparency / Normal** |
| **Google Fast Pair / Xiaomi** (Pixel Buds, Nothing, JBL, OnePlus, Redmi) | BLE Service Data `0xFE2C` / Adv `0x038F` | Passive zero-connection Left / Right / Case battery & charging status |
| **General Bluetooth Peripherals** (Logitech mice, keyboards, controllers) | Win32 `DEVPKEY_Bluetooth_Battery` + BLE GATT `0x180F` | Sub-20ms native PnP battery reading + live BLE GATT fallback |

---

## Quick Start

### Option A: Download Prebuilt Binary (Recommended, No Python Required)

Download the latest Windows 10/11 x64 release from **[GitHub Releases](https://github.com/SprintzerZz/BlueSnap/releases/latest)**:

- **Windows Installer**: `BlueSnap-v*-win64-setup.exe` — guided installer with Start Menu shortcut, optional silent Windows startup, and clean uninstaller.
- **Portable Archive**: `BlueSnap-v*-win64-portable.zip` — unzip and double-click `BlueSnap.exe`.

> **SmartScreen note**: Unsigned open-source builds may trigger a Windows SmartScreen prompt on first launch; click **More info → Run anyway**.

### Option B: Run from Source (Windows 10 2004+ / Windows 11, Python 3.11+)

```powershell
git clone https://github.com/SprintzerZz/BlueSnap.git
cd BlueSnap

python -m venv .venv
.\.venv\Scripts\pip.exe install -e .

# Launch and show the quick flyout
.\.venv\Scripts\python.exe -m bluesnap

# Start silently in the system tray (no console window)
.\.venv\Scripts\pythonw.exe -m bluesnap --minimized
```

You can also double-click [`start.bat`](./start.bat) for zero-console launch, and toggle **Launch at startup** or switch **English / Chinese** live from the Settings tab.

### Build Release Package Locally

```powershell
.\.venv\Scripts\pip.exe install -e ".[dev]"
.\scripts\build_release.ps1
```

### Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## Acknowledgments & Protocol References

BlueSnap is written from scratch in pure Python. Its Windows API architecture and vendor wire codecs were informed by open protocol documentation from the following community projects:

- [ToothTray](https://github.com/m2jean/ToothTray) & [BTAudioSysTrayTool](https://github.com/jeremyleff/BTAudioSysTrayTool) — Core Audio `KSPROPSETID_BtAudio` fast connect/disconnect
- [OpenFreebuds](https://github.com/melianmiko/OpenFreebuds) — Huawei FreeBuds RFCOMM SPP protocol specification
- [based-connect](https://github.com/Denton-L/based-connect) & [bosectl](https://github.com/aaronsb/bosectl) — Bose BMAP protocol specification
- [SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient) — Sony MDR v1/v2 protocol specification
- [AirPodsDesktop](https://github.com/SpriteOvO/AirPodsDesktop) — Apple Continuity BLE advertisement decoding
- [GalaxyBudsClient](https://github.com/timschneeb/GalaxyBudsClient) — Samsung Galaxy Buds RFCOMM protocol specification
- [BatteryDock](https://github.com/jorjanion/BatteryDock) & [4MBatteryTray](https://github.com/CanK1906/4MBatteryTray) — Windows PnP battery & BLE backoff patterns

## License

[MIT License](./LICENSE) © 2026 SprintzerZz
