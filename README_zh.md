# BlueSnap

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  <strong>极速 Windows 11 蓝牙托盘快捷浮窗 · 多厂商 TWS 分耳电量与一键降噪控制</strong>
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

## 为什么做 BlueSnap？

Windows 原生蓝牙在日常使用中长期存在几个高频痛点：
- **打开慢、扫描慢**：系统设置串行执行 Classic Inquiry + SDP + 名称解析，列表经常转圈卡顿。
- **连接繁琐**：切换耳机需要钻进三层「设置 → 蓝牙和其他设备」，且经常不自动切换音频输出。
- **电量藏得深且不准**：系统 PnP 电量常常滞后，看不到 TWS 耳机的 **左耳 / 右耳 / 充电盒独立电量**，桌面端也无法像手机一样一键切降噪。

**BlueSnap** 通过原生 Win32 / Core Audio COM / WinRT 协议栈解决上述全部痛点，提供 EarTrumpet 风格的任务栏托盘秒开体验：

### 核心特性

- **<100ms 列表秒开 + 双栈流式扫描**
  - 使用 `IssueInquiry:=False` 缓存查询 + `PairedStateWatcher` 实时事件监听，打开浮窗瞬间展示所有已配对 Classic / BLE 设备。
  - 扫描页并行监听 Active BLE 广播与 Classic/BLE AEP，按 RSSI 信号强度流式排序，一键过滤无名干扰广播并直接配对。
- **Core Audio 内核流（KS）一键秒连**
  - 通过 `IMMDeviceEnumerator` → `IDeviceTopology` → `IKsControl` 直发 `KSPROPSETID_BtAudio`（`KSPROPERTY_ONESHOT_RECONNECT` / `DISCONNECT`），免进系统设置、不破坏服务绑定；连接后自动通过 `IPolicyConfig` 切换 Windows 默认播放设备。
- **四层融合精准电量 + 任务栏圆环电量图标**
  - 优先级融合：**厂商 RFCOMM 原生协议** → **BLE 厂商广播后台被动监听** → **Win32 SetupAPI `DEVPKEY_Bluetooth_Battery`（~15ms）** → **WinRT BLE GATT `0x180F`（指数退避）**。
  - 任务栏托盘实时绘制高分圆环进度条 + 精确数字电量，支持低电量桌面提醒与 `WM_POWERBROADCAST` 休眠唤醒自动刷新。
- **常驻复用 RFCOMM 长连接池（`RfcommPool`）**
  - 每台已连耳机维护 1 条带独立后台读协程的 WinRT `StreamSocket`，彻底避免高频轮询或连续切换降噪时的 `WSAEADDRINUSE` 端口占用与超时断连。
- **原生 Windows 11 Fluent 外观**
  - 原生 DWM 圆角 + 1px 细边阴影（零外圈毛玻璃白边），支持深色 / 浅色 / 跟随系统主题、设备置顶、托盘右键快捷菜单与无黑框开机静默自启动。

---

## 支持的主流耳机 / TWS 厂商协议

| 品牌 / 生态 | 传输方式与协议 | 支持能力 |
| :--- | :--- | :--- |
| **华为 / 荣耀**（FreeBuds 3/4/5/6, Pro 系列, 4i/5i/6i, SE, FreeClip） | WinRT RFCOMM SPP (`0x5A` + CRC16/XMODEM) | 左/右耳/充电盒独立电量、充电状态、**一键切换降噪 / 轻度降噪 / 通透 / 关闭**（自动区分半入耳与入耳型号） |
| **Bose**（QC35/45/Ultra, NC700, QC Earbuds, SoundLink） | WinRT RFCOMM BMAP (`DECA-FADE-...-DECACAFF`) | 精准电量、兼容 QC35 Legacy ANR 与 NC700/QC Ultra CNC **一键降噪切换** |
| **索尼 Sony**（WH/WF-1000XM3/4/5, LinkBuds, WH-CH, ULT WEAR） | WinRT RFCOMM MDR v1 & v2 (`0x3E..0x3C`) | 头戴单电 / 分耳+充电盒电量与充电状态、**一键切换降噪 / 环境声 / 关闭** |
| **苹果 Apple & Beats**（AirPods 1/2/3/4/Pro 1/2/Max, Beats 20+ 型号） | BLE Continuity `0x004C / 0x07` 后台被动监听 | 免连接自动识别精确型号、左/右耳/充电盒独立电量与充电图标 |
| **三星 Samsung**（Galaxy Buds / Buds+ / Live / Pro / Buds2 / FE / Buds3） | WinRT RFCOMM SPP (`0xFD..0xDD` + CRC16) | 左/右耳/充电盒独立电量、**一键切换降噪 / 环境音 / 关闭** |
| **Anker Soundcore**（Q30/Q35/Q45, Space One, Liberty, Life P3） | WinRT RFCOMM SPP (`0x08 0xEE`) | 实时电量与 **一键切换降噪 / 通透 / 正常** |
| **Google Fast Pair / 小米**（Pixel Buds, Nothing, JBL, OnePlus, Redmi） | BLE Service Data `0xFE2C` / 广播 `0x038F` | 免连接后台解析左/右耳/充电盒电量与充电状态 |
| **通用蓝牙外设**（罗技键鼠、机械键盘、手柄、普通蓝牙耳机） | Win32 `DEVPKEY_Bluetooth_Battery` + BLE GATT `0x180F` | 毫秒级 PnP 电量读取 + BLE GATT 实时兜底 |

---

## 快速开始

### 方式一：直接下载安装包（推荐，免安装 Python）

前往 **[GitHub Releases](https://github.com/SprintzerZz/BlueSnap/releases/latest)** 下载最新版 Windows 10/11 64 位安装包：

- **安装版（推荐）**：`BlueSnap-v*-win64-setup.exe` — 带安装向导、开始菜单快捷方式、可选开机静默自启动与标准卸载入口。
- **绿色便携版**：`BlueSnap-v*-win64-portable.zip` — 解压后直接双击 `BlueSnap.exe` 即可运行。

> **SmartScreen 提示**：开源版本未购买商业代码签名证书，首次运行若 Windows 弹出安全提示，点击「**更多信息 → 仍要运行**」即可。

### 方式二：从源码运行（Windows 10 2004+ / Windows 11，Python 3.11+）

```powershell
git clone https://github.com/SprintzerZz/BlueSnap.git
cd BlueSnap

python -m venv .venv
.\.venv\Scripts\pip.exe install -e .

# 启动并弹出快捷浮窗
.\.venv\Scripts\python.exe -m bluesnap

# 无黑框静默常驻托盘启动
.\.venv\Scripts\pythonw.exe -m bluesnap --minimized
```

也可以直接双击项目根目录的 [`start.bat`](./start.bat) 无黑框启动，并在设置页实时切换 **简体中文 / English**、深浅主题与 **开机静默自启动**。

### 本地一键打包 Release

```powershell
.\.venv\Scripts\pip.exe install -e ".[dev]"
.\scripts\build_release.ps1
```

### 运行测试

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## 致谢与协议参考

BlueSnap 全部代码为原生 Python 从零编写，以下开源项目公开的 Windows 底层机制与蓝牙私有协议逆向文档为本项目提供了宝贵参考：

- [ToothTray](https://github.com/m2jean/ToothTray) & [BTAudioSysTrayTool](https://github.com/jeremyleff/BTAudioSysTrayTool) — Core Audio `KSPROPSETID_BtAudio` 快速连接机制
- [OpenFreebuds](https://github.com/melianmiko/OpenFreebuds) — Huawei FreeBuds RFCOMM SPP 协议规范
- [based-connect](https://github.com/Denton-L/based-connect) & [bosectl](https://github.com/aaronsb/bosectl) — Bose BMAP 协议规范
- [SonyHeadphonesClient](https://github.com/Plutoberth/SonyHeadphonesClient) — Sony MDR v1/v2 协议规范
- [AirPodsDesktop](https://github.com/SpriteOvO/AirPodsDesktop) — Apple Continuity BLE 广播解析
- [GalaxyBudsClient](https://github.com/timschneeb/GalaxyBudsClient) — Samsung Galaxy Buds RFCOMM 协议规范
- [BatteryDock](https://github.com/jorjanion/BatteryDock) & [4MBatteryTray](https://github.com/CanK1906/4MBatteryTray) — Windows PnP 电量与 BLE 指数退避实践

## License

[MIT License](./LICENSE) © 2026 SprintzerZz
