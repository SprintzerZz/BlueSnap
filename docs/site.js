// BlueSnap GitHub Pages — Bilingual Controller, Interactive Stage, FAQ & Live Release Fetcher

const I18N = {
  zh: {
    page_title: "BlueSnap — Windows 10/11 极速蓝牙与 2.4G 无线外设托盘浮窗",
    nav_features: "核心特性",
    nav_protocols: "支持设备",
    nav_download: "下载安装",
    nav_faq: "常见问题",
    nav_cta: "免费下载",
    hero_title: "Windows<br />蓝牙与 2.4G，<br />一秒丝滑掌控。",
    hero_desc:
      "基于 Rust + Tauri 2 原生重构，仅 2.1 MB 绿色单文件。秒开系统托盘浮窗、Core Audio 一键连耳机、主流 TWS 分耳电量与降噪切换，同时免驱直读罗技 2.4G 鼠标键盘电量。",
    hero_cta: "下载安装版",
    hero_also: "也可以：",
    hero_portable: "绿色便携版 (.zip · 2.12 MB)",
    hero_github: "查看 GitHub 源码 (MIT)",
    hero_seal: "Rust 原生<br />2.1 MB",
    tab_home: "双栏主页",
    tab_settings: "10 色主题",
    stage_note: "Arke 风格 DWM 浮窗",
    feat_title: "核心能力，一张托盘全搞定",
    feat_sub: "告别 Windows 三层设置菜单与滞后电量，原生 Win32 + WinRT + Core Audio 协同加速。",
    f1_title: "毫秒级秒开与双栈扫描",
    f1_desc: "已配对秒开，BLE + Classic 并行去重扫描。",
    f2_title: "音频内核流一键秒连",
    f2_desc: "直连驱动重连耳机，并自动切为默认输出。",
    f3_title: "四层电量与托盘圆环",
    f3_desc: "分耳 + 盒电量融合，任务栏实时圆环数字。",
    f4_title: "原生 2.4G 鼠键监控",
    f4_desc: "免装 G HUB 直读罗技 HID++，支持休眠缓存。",
    f5_title: "常驻 RFCOMM 连接池",
    f5_desc: "单连接复用，连续切换降噪零端口冲突。",
    f6_title: "Arke 双栏与 10 色主题",
    f6_desc: "Win11 无白边 DWM 浮窗，支持搜索与双语。",
    feat_cta: "立即免费下载 BlueSnap",
    proto_title: "主流耳机与 2.4G 外设，<br />原生协议全支持",
    proto_sub: "不装臃肿的厂商大套件，一套 2.1 MB 原生 Rust 协议栈统一接管电量与降噪。",
    p1_title: "华为 / 荣耀 FreeBuds",
    p1_desc: "左/右耳/盒电量，自动适配降噪、通透与关闭。",
    p2_title: "Bose QC / NC / Ultra",
    p2_desc: "含 Winsock ch8 通道，支持电量与降噪 / 通透。",
    p3_title: "索尼 WH / WF-1000X",
    p3_desc: "MDR v1/v2 电量读取与降噪 / 环境声切换。",
    p4_title: "Apple AirPods & Beats",
    p4_desc: "免连接被动解析 AirPods 与 Beats 分耳/盒电量。",
    p5_title: "罗技 2.4G 鼠键全系",
    p5_desc: "Lightspeed / Unifying / Bolt 免驱实时电量。",
    p6_title: "三星 · Soundcore · 小米",
    p6_desc: "Galaxy Buds / Fast Pair 及通用 PnP / GATT 兜底。",
    dl_title: "完全免费开源，开箱即用",
    dl_hand: "⚡ Rust + Tauri 2 原生编译 · 告别 27 MB 臃肿运行时 ⚡",
    plan_port_kicker: "Portable ZIP",
    plan_port_title: "绿色便携版",
    port_f1: "单文件原生 BlueSnap.exe，零 Python / Qt 依赖",
    port_f2: "解压双击即用，适合 U 盘随身携带或免安装环境",
    port_f3: "复用 Windows 10/11 内置 Edge WebView2 运行时",
    port_f4: "内含完整蓝牙 + 2.4G HID++ 与 10 色主题功能",
    btn_dl_portable: "下载绿色便携版 (.zip)",
    plan_seal: "推荐<br />安装版",
    plan_setup_kicker: "Windows Installer",
    plan_setup_title: "标准安装版",
    setup_f1: "现代 Inno Setup 向导，免管理员权限一键安装",
    setup_f2: "可选开机静默常驻托盘启动（--minimized 无黑框）",
    setup_f3: "自动创建开始菜单快捷方式与标准卸载程序",
    setup_f4: "覆盖升级自动识别运行实例，保留你的所有配置",
    btn_dl_setup: "下载 Windows 安装版 (.exe)",
    src_title: "想自行编译、核对 SHA256 或贡献新设备协议？",
    src_desc: "全部 Rust 源码、GitHub Actions 透明构建日志与 SHA256SUMS 均公开在 MIT 仓库中。",
    btn_all_releases: "所有版本",
    faq_title: "常见问题",
    q1: "首次运行弹出 Windows SmartScreen 安全提示怎么办？",
    a1: "开源个人项目未购买昂贵的商业 EV 代码签名证书，因此 Windows SmartScreen 首次拦截属于正常现象。所有安装包均由 GitHub Actions 从公开源码直接编译生成并附带 <code>SHA256SUMS.txt</code>，点击弹窗中的「更多信息 → 仍要运行」即可，也可以随时自行 <code>cargo build --release</code> 本地编译。",
    q2: "支持哪些 2.4G 无线鼠标 / 键盘？需要同时开 G HUB 吗？",
    a2: "完全不需要装 G HUB 或 Options+！BlueSnap 通过原生 Win32 <code>hid.dll</code> 实现了罗技 <strong>HID++ 2.0</strong> 协议（Lightspeed / Unifying / Logi Bolt 接收器全系兼容，覆盖 G304、GPW、G502、MX Master、MX Mechanical 等），同时提供标准 USB HID Battery 兜底，并内置 30 分钟鼠标闲置休眠电量保持。",
    q3: "需要额外安装 Python、Qt 或其他运行库吗？",
    a3: "不需要。v0.2+ 已全面采用 Rust + Tauri 2 重构，MSVC 编译产物直接静态链接 WebView2Loader，仅需 Windows 10 (2004+) / Windows 11 自带的 Microsoft Edge WebView2 运行时即可直接启动，体积仅 2.1 MB。",
    q4: "为什么我的耳机切换降噪时不会卡顿或报端口冲突？",
    a4: "BlueSnap 内置常驻复用 <code>RfcommPool</code> 连接池：每台已连接耳机维持单条带独立读线程的 RFCOMM 连接（并对 Bose QC Earbuds 自动启用 Winsock <code>AF_BTH</code> 裸通道 ch8/2），避免反复建连触发 Windows <code>WSAEADDRINUSE</code> 错误。",
    q5: "如何把某个耳机或 2.4G 鼠标固定显示在任务栏圆环电量图标上？",
    a5: "在主页任意设备卡片右侧点击 <code>···</code> 菜单，选择「设为任务栏电量图标」即可永久锁定目标设备；也可以点击「置顶设备」让常用外设始终排在最前面。",
    faq_more: "想反馈 Bug 或提议新增耳机 / 2.4G 外设协议？",
    faq_issue: "前往 GitHub Issues →",
    cta_title: "轻到无感，<br />快到一秒连接。",
    cta_desc: "用一枚 2.1 MB 的 Rust 原生托盘小工具，替代 Windows 繁琐的蓝牙设置与多个臃肿外设驱动。",
    cta_btn: "立即下载 BlueSnap",
  },
  en: {
    page_title: "BlueSnap — Fast Windows 10/11 Bluetooth & 2.4GHz Tray Flyout",
    nav_features: "Features",
    nav_protocols: "Protocols",
    nav_download: "Download",
    nav_faq: "FAQs",
    nav_cta: "Download Free",
    hero_title: "Windows Bluetooth & 2.4G, finally instant.",
    hero_desc:
      "Rebuilt natively in Rust + Tauri 2 as a 2.1 MB standalone binary. Sub-100ms tray flyout, one-click Core Audio connect, multi-vendor TWS battery & ANC toggles, plus driverless Logitech 2.4GHz HID++ monitoring.",
    hero_cta: "Download Setup",
    hero_also: "Or grab:",
    hero_portable: "Portable ZIP (2.12 MB)",
    hero_github: "View Source on GitHub (MIT)",
    hero_seal: "Native Rust<br />2.1 MB",
    tab_home: "Workspace",
    tab_settings: "10 Accents",
    stage_note: "Arke-inspired DWM flyout",
    feat_title: "Everything Windows Bluetooth forgot.",
    feat_sub:
      "Skip three-level Settings menus and stale battery percentages with native Win32, WinRT, and Core Audio APIs.",
    f1_title: "Sub-100ms Open & Scan",
    f1_desc: "Instant paired open & parallel BLE/Classic scan.",
    f2_title: "One-Click KS Audio Connect",
    f2_desc: "Reconnect headphones & auto-switch default output.",
    f3_title: "4-Layer Battery & Tray Ring",
    f3_desc: "L/R/Case battery fusion with taskbar ring gauge.",
    f4_title: "Native 2.4GHz HID Monitor",
    f4_desc: "Driverless Logitech HID++ battery & sleep cache.",
    f5_title: "Persistent RFCOMM Pool",
    f5_desc: "Reusable socket pool for zero-lag ANC switching.",
    f6_title: "Arke UI & 10 Accent Colors",
    f6_desc: "Borderless Win11 DWM flyout with search & i18n.",
    feat_cta: "Download BlueSnap Free",
    proto_title: "Native protocols for your gear, zero bloat.",
    proto_sub:
      "Replace multiple heavy vendor suites with one 2.1 MB Rust binary covering headphones, earbuds, and 2.4GHz peripherals.",
    p1_title: "Huawei / Honor FreeBuds",
    p1_desc: "L/R/Case battery & auto-adapted ANC modes.",
    p2_title: "Bose QC / NC / Ultra",
    p2_desc: "Battery & ANC/Aware over BMAP + Winsock ch8.",
    p3_title: "Sony WH / WF-1000X",
    p3_desc: "MDR v1/v2 battery & ANC / Ambient toggles.",
    p4_title: "Apple AirPods & Beats",
    p4_desc: "Zero-connection BLE Continuity battery readouts.",
    p5_title: "Logitech 2.4GHz Peripherals",
    p5_desc: "Driverless Lightspeed, Unifying & Bolt battery.",
    p6_title: "Samsung · Soundcore · Xiaomi",
    p6_desc: "Galaxy Buds, Fast Pair & universal PnP/GATT.",
    dl_title: "Free, open-source, ready in seconds.",
    dl_hand: "⚡ Native Rust + Tauri 2 build · 12× smaller than Python ⚡",
    plan_port_kicker: "Portable ZIP",
    plan_port_title: "Portable Edition",
    port_f1: "Single standalone BlueSnap.exe, zero Python or Qt runtime",
    port_f2: "Unzip and run anywhere—ideal for USB sticks or clean setups",
    port_f3: "Uses Windows 10/11 built-in Microsoft Edge WebView2",
    port_f4: "Full Bluetooth, 2.4GHz HID++, TWS ANC & 10-accent UI included",
    btn_dl_portable: "Download Portable (.zip)",
    plan_seal: "BEST<br />CHOICE",
    plan_setup_kicker: "Windows Installer",
    plan_setup_title: "Windows Setup",
    setup_f1: "Modern Inno Setup wizard, installs cleanly per-user without UAC",
    setup_f2: "Optional silent tray startup on login (--minimized, zero console)",
    setup_f3: "Adds Start Menu shortcuts and clean Windows uninstaller",
    setup_f4: "In-place upgrades detect running instances and preserve settings",
    btn_dl_setup: "Download Windows Setup (.exe)",
    src_title: "Prefer building from source or verifying SHA256 checksums?",
    src_desc:
      "All Rust source code, reproducible GitHub Actions builds, and SHA256SUMS are public under the MIT License.",
    btn_all_releases: "All Releases",
    faq_title: "Frequently asked questions",
    q1: "Why does Windows SmartScreen show a warning on first launch?",
    a1: "Independent open-source releases don't carry a paid commercial EV code-signing certificate, so SmartScreen flags new binaries. Every installer is compiled transparently by GitHub Actions with published <code>SHA256SUMS.txt</code>—click <strong>More info → Run anyway</strong>, or build locally with <code>cargo build --release</code>.",
    q2: "Which 2.4GHz wireless mice and keyboards work? Do I need G HUB?",
    a2: "No G HUB or Options+ needed. BlueSnap speaks native <strong>Logitech HID++ 2.0</strong> over Win32 <code>hid.dll</code> (Lightspeed, Unifying, and Logi Bolt receivers including G304, GPW, G502, MX Master, and MX Mechanical), plus standard USB HID Battery fallback and a 30-minute idle-sleep battery cache.",
    q3: "Do I need Python, Qt, or external runtimes installed?",
    a3: "No. BlueSnap v0.2+ is written natively in Rust + Tauri 2 with static WebView2Loader linking. It only relies on the Edge WebView2 Runtime already shipped in Windows 11 and modern Windows 10.",
    q4: "Why doesn't rapid ANC switching trigger port conflicts?",
    a4: "BlueSnap keeps one persistent <code>RfcommPool</code> connection per connected headset with a dedicated background reader thread (and Winsock <code>AF_BTH</code> raw ch8/2 transport for Bose QC Earbuds), preventing Windows <code>WSAEADDRINUSE</code> errors.",
    q5: "Can I pin a specific headset or 2.4GHz mouse to the taskbar battery ring?",
    a5: "Yes! Click the <code>···</code> menu on any device card in BlueSnap and choose <strong>Show on tray icon</strong> to lock the taskbar circular gauge to that device, or pin it to the top of your list.",
    faq_more: "Found a bug or want to request a new headphone / 2.4GHz protocol?",
    faq_issue: "Open a GitHub Issue →",
    cta_title: "Tiny footprint.<br />Instant control.",
    cta_desc:
      "Replace clunky Windows Bluetooth settings and bloated vendor suites with one crisp 2.1 MB Rust tray companion.",
    cta_btn: "Download BlueSnap Now",
  },
};

const RELEASE_FALLBACK = {
  tag: "v0.2.1",
  setupUrl: "https://github.com/SprintzerZz/BlueSnap/releases/download/v0.2.1/BlueSnap-v0.2.1-win64-setup.exe",
  setupSize: "3.38 MB",
  portableUrl: "https://github.com/SprintzerZz/BlueSnap/releases/download/v0.2.1/BlueSnap-v0.2.1-win64-portable.zip",
  portableSize: "2.12 MB",
  shaUrl: "https://github.com/SprintzerZz/BlueSnap/releases/download/v0.2.1/SHA256SUMS.txt",
};

let currentLang = (navigator.language || "zh").toLowerCase().startsWith("zh") ? "zh" : "en";
let latestRelease = { ...RELEASE_FALLBACK };

function applyReleaseUI() {
  const r = latestRelease;
  const verText = `BlueSnap ${r.tag}`;
  const metaText = `Windows 10 / 11 x64 · ${r.setupSize} Setup`;
  document.getElementById("hero-version").textContent = verText;
  document.getElementById("hero-meta").textContent = metaText;
  document.getElementById("hero-download-btn").href = r.setupUrl;
  document.getElementById("hero-portable-link").href = r.portableUrl;
  document.getElementById("card-portable-btn").href = r.portableUrl;
  document.getElementById("card-setup-btn").href = r.setupUrl;
  document.getElementById("bottom-download-btn").href = r.setupUrl;
  document.getElementById("sha-link").href = r.shaUrl;
  document.getElementById("portable-size").textContent = r.portableSize;
  document.getElementById("setup-size").textContent = r.setupSize;
  document.getElementById("portable-ver").textContent = `${r.tag} · x64`;
  document.getElementById("setup-ver").textContent = `${r.tag} · x64`;

  const portLink = document.getElementById("hero-portable-link");
  portLink.textContent =
    currentLang === "zh"
      ? `绿色便携版 (.zip · ${r.portableSize})`
      : `Portable ZIP (${r.portableSize})`;
}

function applyLang(lang) {
  currentLang = lang;
  const dict = I18N[lang] || I18N.zh;
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  document.title = dict.page_title;
  document.getElementById("lang-btn").textContent = lang === "zh" ? "EN" : "中文";

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (!(key in dict)) return;
    if (dict[key].includes("<")) {
      el.innerHTML = dict[key];
    } else {
      el.textContent = dict[key];
    }
  });
  applyReleaseUI();
}

async function fetchLatestRelease() {
  try {
    const res = await fetch("https://api.github.com/repos/SprintzerZz/BlueSnap/releases/latest", {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (!res.ok) return;
    const data = await res.json();
    if (!data || !data.tag_name || !Array.isArray(data.assets)) return;

    const setup = data.assets.find((a) => a.name.endsWith("-setup.exe"));
    const port = data.assets.find((a) => a.name.endsWith("-portable.zip"));
    const sha = data.assets.find((a) => a.name === "SHA256SUMS.txt");

    const fmtMb = (bytes) => `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    latestRelease = {
      tag: data.tag_name,
      setupUrl: setup ? setup.browser_download_url : RELEASE_FALLBACK.setupUrl,
      setupSize: setup ? fmtMb(setup.size) : RELEASE_FALLBACK.setupSize,
      portableUrl: port ? port.browser_download_url : RELEASE_FALLBACK.portableUrl,
      portableSize: port ? fmtMb(port.size) : RELEASE_FALLBACK.portableSize,
      shaUrl: sha ? sha.browser_download_url : RELEASE_FALLBACK.shaUrl,
    };
    applyReleaseUI();
  } catch {
    // Keep instant v0.2.1 fallback silently
  }
}

document.addEventListener("DOMContentLoaded", () => {
  // Language toggle (support ?lang=en or ?lang=zh for direct sharing)
  const qLang = new URLSearchParams(location.search).get("lang");
  if (qLang === "en" || qLang === "zh") {
    currentLang = qLang;
  }
  applyLang(currentLang);

  document.getElementById("lang-btn").addEventListener("click", () => {
    applyLang(currentLang === "zh" ? "en" : "zh");
  });

  // Hero stage preview tabs
  document.querySelectorAll(".stage-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.screen;
      document.querySelectorAll(".stage-tab").forEach((t) => {
        const active = t.dataset.screen === target;
        t.classList.toggle("active", active);
        t.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll("[data-screen-img]").forEach((img) => {
        img.classList.toggle("active", img.dataset.screenImg === target);
      });
    });
  });

  // FAQ accordion
  document.querySelectorAll(".faq-q").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".faq-item");
      const opening = !item.classList.contains("open");
      document.querySelectorAll(".faq-item").forEach((el) => {
        el.classList.remove("open");
        el.querySelector(".faq-q").setAttribute("aria-expanded", "false");
      });
      if (opening) {
        item.classList.add("open");
        btn.setAttribute("aria-expanded", "true");
      }
    });
  });

  fetchLatestRelease();
});
