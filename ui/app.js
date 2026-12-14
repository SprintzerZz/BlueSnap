// BlueSnap Tauri 2 Frontend — Koimsurai/Arke Two-Column Workspace Controller

const invoke = (cmd, args = {}) => window.__TAURI__.core.invoke(cmd, args);
const listen = (ev, cb) => window.__TAURI__.event.listen(ev, cb);

const ACCENT_SWATCHES = [
  { key: "orange", hex: "#FB923C" },
  { key: "blue", hex: "#2196F3" },
  { key: "indigo", hex: "#6366F1" },
  { key: "purple", hex: "#A855F7" },
  { key: "pink", hex: "#EC4899" },
  { key: "red", hex: "#EF4444" },
  { key: "amber", hex: "#D97706" },
  { key: "green", hex: "#22C55E" },
  { key: "teal", hex: "#14B8A6" },
  { key: "graphite", hex: "#64748B" },
];

const ICONS = {
  home: `<svg viewBox="0 0 18 18"><path d="M2.8 8.4L9 3.2l6.2 5.2"/><path d="M4.5 7.2v7.2h9V7.2"/></svg>`,
  nearby: `<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="1.6" fill="currentColor" stroke="none"/><path d="M6.2 6.2a4 4 0 0 0 0 5.6M11.8 6.2a4 4 0 0 1 0 5.6"/><path d="M3.8 3.8a7.4 7.4 0 0 0 0 10.4M14.2 3.8a7.4 7.4 0 0 1 0 10.4"/></svg>`,
  settings: `<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="2.5"/><path d="M9 2.5v1.8M9 13.7v1.8M2.5 9h1.8M13.7 9h1.8M4.4 4.4l1.3 1.3M12.3 12.3l1.3 1.3M13.6 4.4l-1.3 1.3M5.7 12.3l-1.3 1.3"/></svg>`,
  external: `<svg viewBox="0 0 18 18"><path d="M10.5 3.5h4v4M14.5 3.5L8.5 9.5"/><path d="M13 10.5v3.5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h3.5"/></svg>`,
  search: `<svg viewBox="0 0 18 18"><circle cx="8" cy="8" r="4.8"/><path d="M11.6 11.6l3.2 3.2"/></svg>`,
  refresh: `<svg viewBox="0 0 18 18"><path d="M14.5 9a5.5 5.5 0 1 1-1.6-3.9"/><path d="M14.5 3.6v2.8h-2.8"/></svg>`,
  pin: `<svg viewBox="0 0 18 18"><path d="M7.2 3.8l7 7"/><path d="M8.5 5.1l-3.4 3.4 4.4 4.4 3.4-3.4"/><path d="M6.4 11.6L3.5 14.5"/></svg>`,
  close: `<svg viewBox="0 0 18 18"><path d="M4.8 4.8l8.4 8.4M13.2 4.8l-8.4 8.4"/></svg>`,
  more: `<svg viewBox="0 0 16 16" style="width:14px;height:14px;fill:currentColor;stroke:none"><circle cx="3.5" cy="8" r="1.2"/><circle cx="8" cy="8" r="1.2"/><circle cx="12.5" cy="8" r="1.2"/></svg>`,
  theme: `<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="6"/><path d="M9 3a6 6 0 0 1 0 12z" fill="currentColor" stroke="none"/></svg>`,
  droplet: `<svg viewBox="0 0 18 18"><path d="M9 2.6S4.2 8 4.2 11.2a4.8 4.8 0 0 0 9.6 0C13.8 8 9 2.6 9 2.6z"/></svg>`,
  globe: `<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="6"/><path d="M3 9h12M9 3a9 9 0 0 1 0 12M9 3a9 9 0 0 0 0 12"/></svg>`,
  power: `<svg viewBox="0 0 18 18"><path d="M9 2.8v5.5M5.3 5a5.5 5.5 0 1 0 7.4 0"/></svg>`,
  audio: `<svg viewBox="0 0 18 18"><path d="M3 7.5v3h3l3.8 3.2V4.3L6 7.5zM12.6 6.5a3.5 3.5 0 0 1 0 5"/></svg>`,
  bell: `<svg viewBox="0 0 18 18"><path d="M5 7.5a4 4 0 0 1 8 0c0 3 1.4 4.2 1.4 4.2H3.6S5 10.5 5 7.5zM7.6 14.3a1.6 1.6 0 0 0 2.8 0"/></svg>`,
  battery: `<svg viewBox="0 0 18 18"><rect x="2.5" y="5.5" width="11.5" height="7" rx="1.5"/><path d="M15.5 7.6v2.8"/></svg>`,
  bolt: `<svg class="bolt-svg" viewBox="0 0 10 14"><path d="M6.2 0L0 7.8h4.5L3.2 14 10 5.8H5.4z"/></svg>`,
  headphones: `<svg viewBox="0 0 24 24"><path d="M4 13a8 8 0 0 1 16 0"/><rect x="3" y="13" width="3.5" height="6.5" rx="1.5" fill="currentColor" stroke="none"/><rect x="17.5" y="13" width="3.5" height="6.5" rx="1.5" fill="currentColor" stroke="none"/></svg>`,
  earbuds: `<svg viewBox="0 0 24 24"><circle cx="8" cy="9" r="3.2"/><path d="M8 12.2v6.3"/><circle cx="16" cy="9" r="3.2"/><path d="M16 12.2v6.3"/></svg>`,
  speaker: `<svg viewBox="0 0 24 24"><rect x="6.5" y="3.5" width="11" height="17" rx="2.2"/><circle cx="12" cy="14.5" r="3"/><circle cx="12" cy="8" r="1.4"/></svg>`,
  mouse: `<svg viewBox="0 0 24 24"><rect x="7" y="4" width="10" height="16" rx="5"/><path d="M12 7.5v3.5"/></svg>`,
  keyboard: `<svg viewBox="0 0 24 24"><rect x="3" y="6.5" width="18" height="11" rx="2"/><path d="M6.5 10h2M11 10h2M15.5 10h2M7.5 14h9"/></svg>`,
  gamepad: `<svg viewBox="0 0 24 24"><rect x="3.5" y="7.5" width="17" height="9" rx="4.5"/><path d="M8.5 10v4M6.5 12h4"/><circle cx="15.5" cy="11" r="0.8" fill="currentColor" stroke="none"/><circle cx="17.5" cy="13" r="0.8" fill="currentColor" stroke="none"/></svg>`,
  phone: `<svg viewBox="0 0 24 24"><rect x="7" y="3.5" width="10" height="17" rx="2"/><path d="M10.5 17.5h3"/></svg>`,
  wearable: `<svg viewBox="0 0 24 24"><rect x="7.5" y="7" width="9" height="10" rx="2.2"/><path d="M9.5 7V4.5h5V7M9.5 17v2.5h5V17"/></svg>`,
  other: `<svg viewBox="0 0 24 24"><path d="M7.5 8.5l9 7-4.5 4V4.5l4.5 4-9 7"/></svg>`,
};

let state = {
  devices: [],
  scan_results: [],
  is_scanning: false,
  radio_on: true,
  config: {
    pinned_addresses: [],
    tray_device_address: "",
    hide_unnamed_scan: true,
    low_battery_threshold: 20,
    low_battery_notify: true,
    launch_at_startup: false,
    pin_flyout_window: false,
    auto_switch_audio_output: true,
    theme_mode: "system",
    accent_color: "orange",
    language: "system",
  },
  resolved_lang: "zh",
  resolved_dark: true,
};

let activePage = 0; // 0=home/paired, 1=nearby, 2=settings
let searchQuery = "";
let bannerTimer = null;

function t(key, vars) {
  return window.tr(key, state.resolved_lang, vars);
}

function batteryColorVar(lvl) {
  if (lvl == null) return "var(--text-subtle)";
  if (lvl <= state.config.low_battery_threshold) return "var(--danger)";
  if (lvl <= 40) return "var(--warning)";
  return "var(--synced)";
}

function primaryBatteryLevel(bat) {
  if (!bat) return null;
  if (bat.level != null) return Math.max(0, Math.min(100, bat.level));
  const ears = [bat.left, bat.right].filter((v) => v != null);
  if (ears.length > 0) return Math.min(...ears);
  if (bat.case != null) return Math.max(0, Math.min(100, bat.case));
  return null;
}

function hasTwsDetail(bat) {
  return Boolean(bat && (bat.left != null || bat.right != null || bat.case != null));
}

function showBanner(msg, isError) {
  const el = document.getElementById("status-banner");
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
  el.classList.remove("hidden");
  clearTimeout(bannerTimer);
  bannerTimer = setTimeout(() => el.classList.add("hidden"), 4500);
}

function setToggle(id, checked) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.toggle("checked", Boolean(checked));
  el.setAttribute("aria-checked", String(Boolean(checked)));
}

function switchPage(idx) {
  activePage = idx;
  document.getElementById("page-paired").classList.toggle("active", idx === 0);
  document.getElementById("page-nearby").classList.toggle("active", idx === 1);
  document.getElementById("page-settings").classList.toggle("active", idx === 2);
  document.getElementById("nav-home").classList.toggle("active", idx === 0);
  document.getElementById("nav-nearby").classList.toggle("active", idx === 1);
  document.getElementById("nav-settings").classList.toggle("active", idx === 2);
  hideContextMenu();
  renderCanvasBar();
}

function renderCanvasBar() {
  const titleEl = document.getElementById("canvas-title");
  const actionsEl = document.getElementById("canvas-actions");
  actionsEl.innerHTML = "";

  if (activePage === 0) {
    titleEl.textContent = t("crumb_home");
    const connected = state.devices.filter((d) => d.state === "connected").length;
    const meta = document.createElement("span");
    meta.className = "mono-meta";
    meta.textContent = connected > 0 ? t("connected_count", { n: connected }) : t("not_connected");
    actionsEl.appendChild(meta);
  } else if (activePage === 1) {
    titleEl.textContent = t("crumb_nearby");

    const total = state.scan_results.length;
    const unnamed = state.scan_results.filter((d) => d.is_unnamed).length;
    const hideUnnamed = Boolean(state.config.hide_unnamed_scan);
    const shown = hideUnnamed ? total - unnamed : total;

    const countEl = document.createElement("span");
    countEl.className = "mono-meta";
    if (total === 0) {
      countEl.textContent = state.is_scanning ? t("scan_scanning") : "";
    } else if (hideUnnamed && unnamed > 0) {
      countEl.textContent = t("scan_count_hidden", { shown, hidden: unnamed });
    } else {
      countEl.textContent = t("scan_count", { total });
    }
    actionsEl.appendChild(countEl);

    const hideBtn = document.createElement("button");
    hideBtn.type = "button";
    hideBtn.className = `chip-btn${hideUnnamed ? " active" : ""}`;
    hideBtn.textContent = t("scan_hide_unnamed");
    hideBtn.addEventListener("click", () =>
      invoke("update_config", { patch: { hide_unnamed_scan: !state.config.hide_unnamed_scan } })
    );
    actionsEl.appendChild(hideBtn);

    const scanBtn = document.createElement("button");
    scanBtn.type = "button";
    scanBtn.className = `pill-btn ${state.is_scanning ? "secondary" : "primary"}`;
    scanBtn.textContent = state.is_scanning
      ? t("scan_stop")
      : state.scan_results.length > 0
      ? t("scan_rescan")
      : t("scan_start");
    scanBtn.addEventListener("click", () => {
      if (state.is_scanning) invoke("stop_scan");
      else invoke("start_scan");
    });
    actionsEl.appendChild(scanBtn);
  } else {
    titleEl.textContent = t("crumb_settings");
  }
}

function renderChrome() {
  document.documentElement.setAttribute("data-theme", state.resolved_dark ? "dark" : "light");
  document.documentElement.setAttribute("data-accent", state.config.accent_color || "orange");
  document.body.classList.toggle("lang-en", state.resolved_lang === "en");

  // Titlebar controls
  document.getElementById("btn-refresh").title = t("tip_refresh");
  const btnPin = document.getElementById("btn-pin");
  btnPin.title = t("tip_pin");
  btnPin.classList.toggle("active", Boolean(state.config.pin_flyout_window));
  document.getElementById("btn-close").title = t("tip_close");
  document.getElementById("sw-radio").title = t("tip_radio");
  document.getElementById("search-input").placeholder = t("search_placeholder");

  const radioOn = state.radio_on !== false;
  setToggle("sw-radio", radioOn);

  // Sidebar labels & badges
  document.getElementById("lbl-nav-home").textContent = t("nav_home");
  document.getElementById("lbl-nav-nearby").textContent = t("nav_nearby");
  document.getElementById("lbl-nav-settings").textContent = t("nav_settings");
  document.getElementById("lbl-nav-win").textContent = t("nav_win_settings");
  document.getElementById("lbl-side-active").textContent = t("side_active");
  document.getElementById("badge-paired").textContent = String(state.devices.length);
  document.getElementById("scan-pulse").classList.toggle("hidden", !state.is_scanning);

  // Sidebar active connected devices list
  const sideList = document.getElementById("sidebar-active-list");
  sideList.innerHTML = "";
  const connected = state.devices.filter((d) => d.state === "connected");
  if (connected.length === 0) {
    const emp = document.createElement("div");
    emp.className = "side-empty";
    emp.textContent = t("side_no_active");
    sideList.appendChild(emp);
  } else {
    for (const d of connected) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "side-dev-item";
      const lvl = primaryBatteryLevel(d.battery);
      btn.innerHTML = `
        <span class="led-dot on"></span>
        <span class="side-dev-name" title="${escapeHtml(d.name)}">${escapeHtml(d.name)}</span>
        ${lvl != null ? `<span class="side-dev-bat">${lvl}%</span>` : ""}
      `;
      btn.addEventListener("click", () => switchPage(0));
      sideList.appendChild(btn);
    }
  }

  // Sidebar bottom radio status
  document.getElementById("footer-led").classList.toggle("on", radioOn);
  document.getElementById("footer-status").textContent = t(radioOn ? "bt_on" : "bt_off");

  // Settings strings & states
  document.getElementById("set-grp-appearance").textContent = t("set_grp_appearance");
  document.getElementById("set-grp-general").textContent = t("set_grp_general");
  document.getElementById("set-grp-audio").textContent = t("set_grp_audio");
  document.getElementById("set-theme-title").textContent = t("set_theme_title");
  document.getElementById("set-theme-desc").textContent = t("set_theme_desc");
  document.getElementById("lbl-theme-light").textContent = t("theme_light");
  document.getElementById("lbl-theme-dark").textContent = t("theme_dark");
  document.getElementById("lbl-theme-system").textContent = t("theme_system");
  document.getElementById("set-accent-title").textContent = t("set_accent_title");
  document.getElementById("set-accent-desc").textContent = t("set_accent_desc");
  document.getElementById("accent-name-label").textContent = t(
    `accent_${state.config.accent_color || "orange"}`
  );

  document.getElementById("set-lang-title").textContent = t("set_lang_title");
  document.getElementById("set-lang-desc").textContent = t("set_lang_desc");
  document.getElementById("set-autostart-title").textContent = t("set_autostart_title");
  document.getElementById("set-autostart-desc").textContent = t("set_autostart_desc");
  document.getElementById("set-audio-title").textContent = t("set_audio_title");
  document.getElementById("set-audio-desc").textContent = t("set_audio_desc");
  document.getElementById("set-lowbat-title").textContent = t("set_lowbat_title");
  document.getElementById("set-lowbat-desc").textContent = t("set_lowbat_desc");
  document.getElementById("set-threshold-title").textContent = t("set_threshold_title");
  document.getElementById("set-threshold-desc").textContent = t("set_threshold_desc");

  setToggle("sw-autostart", state.config.launch_at_startup);
  setToggle("sw-auto-audio", state.config.auto_switch_audio_output);
  setToggle("sw-low-bat", state.config.low_battery_notify);

  const thresh = state.config.low_battery_threshold;
  document.getElementById("val-thresh").textContent = `${thresh}%`;
  document.getElementById("btn-thresh-dec").disabled = thresh <= 10;
  document.getElementById("btn-thresh-inc").disabled = thresh >= 50;

  document.querySelectorAll("#theme-cards .theme-card").forEach((card) => {
    card.classList.toggle("active", state.config.theme_mode === card.dataset.val);
  });

  document.querySelectorAll("#accent-swatches .swatch-btn").forEach((sw) => {
    sw.classList.toggle("active", (state.config.accent_color || "orange") === sw.dataset.val);
  });

  const langLabels = { system: t("lang_system"), zh: t("lang_zh"), en: t("lang_en") };
  document.querySelectorAll("#seg-lang .seg-opt").forEach((btn) => {
    const val = btn.dataset.val;
    btn.textContent = langLabels[val];
    btn.classList.toggle("active", state.config.language === val);
  });

  renderCanvasBar();
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function ancLabelFor(mode, modes) {
  if (mode === "anc") return modes.includes("anc_light") ? t("anc_balanced") : t("anc_on");
  if (mode === "anc_light") return t("anc_light");
  if (mode === "transparency") return t("anc_aware");
  if (mode === "off") return t("anc_off");
  return mode;
}

function matchesSearch(name, mac) {
  if (!searchQuery) return true;
  const q = searchQuery.toLowerCase();
  return name.toLowerCase().includes(q) || mac.toLowerCase().includes(q);
}

/* Arke Drive-style Connected Card */
function buildDriveCard(dev, spanWide) {
  const isPinned = state.config.pinned_addresses.includes(dev.address);
  const isTrayTarget = state.config.tray_device_address === dev.address;
  const hasAnc = dev.supports_anc && dev.supported_anc_modes && dev.supported_anc_modes.length > 0;
  const isTws = hasTwsDetail(dev.battery);

  const card = document.createElement("div");
  card.className = `drive-card${spanWide || hasAnc || isTws ? " wide" : ""}`;

  // Top row
  const top = document.createElement("div");
  top.className = "drive-top";

  const tile = document.createElement("div");
  tile.className = "cat-icon-tile";
  tile.innerHTML = ICONS[dev.category] || ICONS.other;
  top.appendChild(tile);

  const mid = document.createElement("div");
  mid.className = "drive-mid";

  const nameRow = document.createElement("div");
  nameRow.className = "name-row";
  const nameEl = document.createElement("div");
  nameEl.className = "device-name";
  nameEl.textContent = dev.name;
  nameEl.title = `${dev.name}\n${dev.formatted_mac}`;
  nameRow.appendChild(nameEl);
  if (isPinned) {
    const pm = document.createElement("span");
    pm.className = "pin-mark";
    pm.title = t("tip_pinned");
    pm.innerHTML = ICONS.pin;
    nameRow.appendChild(pm);
  }
  mid.appendChild(nameRow);

  const sub = document.createElement("div");
  sub.className = "drive-sub";
  const protoLabel = dev.vendor_label || (dev.battery && dev.battery.protocol_label) || "";
  sub.innerHTML = `<span class="led-dot on"></span><span>${t("status_connected")}</span>${
    protoLabel && protoLabel !== "PnP" ? `<span class="proto-tag">${escapeHtml(protoLabel)}</span>` : ""
  }`;
  mid.appendChild(sub);
  top.appendChild(mid);

  const actions = document.createElement("div");
  actions.className = "row-actions";

  const moreBtn = document.createElement("button");
  moreBtn.type = "button";
  moreBtn.className = "more-btn";
  moreBtn.title = t("tip_more");
  moreBtn.innerHTML = ICONS.more;
  moreBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    openDeviceMenu(e, dev, isPinned, isTrayTarget);
  });
  actions.appendChild(moreBtn);

  const is24g = dev.protocol === "hid_24g";
  if (!is24g) {
    const discBtn = document.createElement("button");
    discBtn.type = "button";
    discBtn.className = "pill-btn secondary";
    discBtn.textContent = t("btn_disconnect");
    discBtn.addEventListener("click", () => invoke("toggle_connection", { address: dev.address }));
    actions.appendChild(discBtn);
  }

  top.appendChild(actions);
  card.appendChild(top);

  // Arke Drive-style Battery Bar(s)
  if (isTws) {
    const cells = [];
    if (dev.battery.left != null) cells.push({ label: "L", level: dev.battery.left, chg: dev.battery.left_charging });
    if (dev.battery.right != null) cells.push({ label: "R", level: dev.battery.right, chg: dev.battery.right_charging });
    if (dev.battery.case != null) cells.push({ label: t("case_short"), level: dev.battery.case, chg: dev.battery.case_charging });

    const deck = document.createElement("div");
    deck.className = "tws-bars";
    cells.forEach((cell, i) => {
      if (i > 0) {
        const d = document.createElement("div");
        d.className = "tws-div";
        deck.appendChild(d);
      }
      const col = batteryColorVar(cell.level);
      const low = cell.level <= state.config.low_battery_threshold;
      const c = document.createElement("div");
      c.className = "tws-cell";
      c.innerHTML = `
        <div class="tws-cell-top">
          <span class="tws-lbl">${cell.label}</span>
          <span class="tws-val${low ? " low" : ""}">${cell.level}%${cell.chg ? ICONS.bolt : ""}</span>
        </div>
        <div class="drive-bar-track">
          <span class="drive-bar-fill" style="width:${Math.max(4, cell.level)}%;background:${col}"></span>
        </div>
      `;
      deck.appendChild(c);
    });
    card.appendChild(deck);
  } else if (primaryBatteryLevel(dev.battery) != null) {
    const lvl = primaryBatteryLevel(dev.battery);
    const col = lvl <= state.config.low_battery_threshold ? "var(--danger)" : "var(--signal)";
    const meter = document.createElement("div");
    meter.className = "drive-meter";
    meter.innerHTML = `
      <div class="drive-bar-track">
        <span class="drive-bar-fill" style="width:${Math.max(5, lvl)}%;background:${col}"></span>
      </div>
      <div class="drive-meter-caption">
        <span>${t("battery_tip", { text: `${lvl}%` })}${dev.battery.is_charging ? ` · ${t("charging")}` : ""}</span>
        <span>${escapeHtml(is24g ? dev.formatted_mac : dev.formatted_mac.slice(-5))}</span>
      </div>
    `;
    card.appendChild(meter);
  }

  // Arke Segmented ANC Control
  if (hasAnc) {
    const strip = document.createElement("div");
    strip.className = "anc-strip";
    for (const mode of dev.supported_anc_modes) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `anc-btn${dev.anc_mode === mode ? " active" : ""}`;
      b.textContent = ancLabelFor(mode, dev.supported_anc_modes);
      b.addEventListener("click", () => invoke("set_anc_mode", { address: dev.address, mode }));
      strip.appendChild(b);
    }
    card.appendChild(strip);
  }

  return card;
}

/* Arke Unified List Row (Disconnected / Connecting Paired Device) */
function buildPairedListRow(dev) {
  const isBusy = dev.state === "connecting" || dev.state === "disconnecting";
  const isPinned = state.config.pinned_addresses.includes(dev.address);
  const isTrayTarget = state.config.tray_device_address === dev.address;

  const row = document.createElement("div");
  row.className = "list-row";

  const tile = document.createElement("div");
  tile.className = "cat-icon-tile muted";
  tile.innerHTML = ICONS[dev.category] || ICONS.other;
  row.appendChild(tile);

  const mid = document.createElement("div");
  mid.className = "list-row-mid";

  const nameRow = document.createElement("div");
  nameRow.className = "name-row";
  const nameEl = document.createElement("div");
  nameEl.className = "device-name";
  nameEl.textContent = dev.name;
  nameEl.title = `${dev.name}\n${dev.formatted_mac}`;
  nameRow.appendChild(nameEl);
  if (isPinned) {
    const pm = document.createElement("span");
    pm.className = "pin-mark";
    pm.title = t("tip_pinned");
    pm.innerHTML = ICONS.pin;
    nameRow.appendChild(pm);
  }
  mid.appendChild(nameRow);

  const sub = document.createElement("div");
  sub.className = "list-row-sub";
  const protoLabel = dev.vendor_label || (dev.battery && dev.battery.protocol_label) || "";
  const lvl = primaryBatteryLevel(dev.battery);
  let subHtml = `<span>${t(`status_${dev.state}`)}</span>`;
  if (protoLabel && protoLabel !== "PnP") {
    subHtml += `<span>·</span><span class="mono-meta">${escapeHtml(protoLabel)}</span>`;
  }
  if (lvl != null) {
    const col = batteryColorVar(lvl);
    subHtml += `<span>·</span><span class="mini-bat"><span class="mini-bat-track"><span class="mini-bat-fill" style="width:${Math.max(12, lvl)}%;background:${col}"></span></span><span class="mono-meta">${lvl}%</span></span>`;
  }
  sub.innerHTML = subHtml;
  mid.appendChild(sub);
  row.appendChild(mid);

  const actions = document.createElement("div");
  actions.className = "row-actions";

  const moreBtn = document.createElement("button");
  moreBtn.type = "button";
  moreBtn.className = "more-btn";
  moreBtn.title = t("tip_more");
  moreBtn.innerHTML = ICONS.more;
  moreBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    openDeviceMenu(e, dev, isPinned, isTrayTarget);
  });
  actions.appendChild(moreBtn);

  const actBtn = document.createElement("button");
  actBtn.type = "button";
  actBtn.className = "pill-btn standard";
  actBtn.disabled = isBusy;
  actBtn.textContent =
    dev.state === "connecting"
      ? t("btn_connecting")
      : dev.state === "disconnecting"
      ? t("btn_disconnecting")
      : t("btn_connect");
  actBtn.addEventListener("click", () => invoke("toggle_connection", { address: dev.address }));
  actions.appendChild(actBtn);

  row.appendChild(actions);
  return row;
}

function renderPairedPage() {
  const scroll = document.getElementById("paired-scroll");
  const prevTop = scroll.scrollTop;
  scroll.innerHTML = "";

  const filtered = state.devices.filter((d) => matchesSearch(d.name, d.formatted_mac));
  if (filtered.length === 0) {
    const emp = document.createElement("div");
    emp.className = "empty-state";
    emp.textContent = searchQuery ? t("empty_search", { q: searchQuery }) : t("empty_paired");
    scroll.appendChild(emp);
    return;
  }

  const connected = filtered.filter((d) => d.state === "connected");
  const idle = filtered.filter((d) => d.state !== "connected");

  // Section 1: Connected Devices (Arke Drive Cards)
  if (connected.length > 0) {
    const sec = document.createElement("div");
    const head = document.createElement("div");
    head.className = "section-heading";
    head.textContent = t("section_connected");
    sec.appendChild(head);

    const grid = document.createElement("div");
    grid.className = "drive-grid";
    const isNaturallyWide = (d) =>
      (d.supports_anc && d.supported_anc_modes && d.supported_anc_modes.length > 0) ||
      hasTwsDetail(d.battery);
    const compactDevices = connected.filter((d) => !isNaturallyWide(d));
    const orphanAddr =
      compactDevices.length % 2 === 1
        ? compactDevices[compactDevices.length - 1].address
        : null;
    for (const d of connected) {
      grid.appendChild(buildDriveCard(d, d.address === orphanAddr));
    }
    sec.appendChild(grid);
    scroll.appendChild(sec);
  }

  // Section 2: Disconnected Paired Devices (Arke Unified List Box)
  if (idle.length > 0) {
    const sec = document.createElement("div");
    const head = document.createElement("div");
    head.className = "section-heading";
    head.textContent = t("section_other_paired");
    sec.appendChild(head);

    const box = document.createElement("div");
    box.className = "unified-list";
    for (const d of idle) {
      box.appendChild(buildPairedListRow(d));
    }
    sec.appendChild(box);
    scroll.appendChild(sec);
  }
  scroll.scrollTop = prevTop;
}

function signalBarCount(rssi) {
  if (rssi == null) return 0;
  if (rssi >= -55) return 4;
  if (rssi >= -68) return 3;
  if (rssi >= -80) return 2;
  return 1;
}

function renderScanPage() {
  const scroll = document.getElementById("scan-scroll");
  const prevTop = scroll.scrollTop;
  scroll.innerHTML = "";

  const hideUnnamed = Boolean(state.config.hide_unnamed_scan);
  const visible = state.scan_results
    .filter((d) => !(hideUnnamed && d.is_unnamed))
    .filter((d) => matchesSearch(d.name, d.formatted_mac));

  if (visible.length === 0) {
    const emp = document.createElement("div");
    emp.className = "empty-state";
    emp.textContent = searchQuery
      ? t("empty_search", { q: searchQuery })
      : t(state.is_scanning ? "empty_scanning" : "empty_scan_idle");
    scroll.appendChild(emp);
    return;
  }

  const box = document.createElement("div");
  box.className = "unified-list";

  for (const cand of visible.slice(0, 120)) {
    const row = document.createElement("div");
    row.className = "list-row";

    const tile = document.createElement("div");
    tile.className = "cat-icon-tile muted";
    tile.innerHTML = ICONS[cand.category] || ICONS.other;
    row.appendChild(tile);

    const mid = document.createElement("div");
    mid.className = "list-row-mid";

    const proto = cand.protocol === "ble" ? "BLE" : cand.protocol === "dual" ? "Dual" : "Classic";
    const rssiPart = cand.rssi != null ? ` · ${cand.rssi} dBm` : "";
    const metaText = `${proto} · ${cand.formatted_mac}${rssiPart}`;

    const nameEl = document.createElement("div");
    nameEl.className = "device-name";
    nameEl.textContent = cand.name;
    nameEl.title = `${cand.name}\n${metaText}`;
    mid.appendChild(nameEl);

    const sub = document.createElement("div");
    sub.className = "list-row-sub mono-meta";
    sub.textContent = metaText;
    mid.appendChild(sub);

    row.appendChild(mid);

    const lit = signalBarCount(cand.rssi);
    const sig = document.createElement("div");
    sig.className = "signal-bars";
    sig.title = cand.rssi != null ? `${cand.rssi} dBm` : t("signal_unknown");
    [4, 7, 10, 13].forEach((h, i) => {
      const bar = document.createElement("span");
      bar.className = `signal-bar${i < lit ? " lit" : ""}`;
      bar.style.height = `${h}px`;
      sig.appendChild(bar);
    });
    row.appendChild(sig);

    const pairBtn = document.createElement("button");
    pairBtn.type = "button";
    pairBtn.className = "pill-btn standard";
    pairBtn.textContent = t("btn_pair");
    pairBtn.addEventListener("click", () => invoke("pair_device_cmd", { candidate: cand }));
    row.appendChild(pairBtn);

    box.appendChild(row);
  }

  scroll.appendChild(box);
  scroll.scrollTop = prevTop;
}

function openDeviceMenu(event, dev, isPinned, isTrayTarget) {
  const menu = document.getElementById("context-menu");
  menu.innerHTML = "";

  const addItem = (label, onClick, isDanger = false) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `ctx-item${isDanger ? " danger" : ""}`;
    btn.textContent = label;
    btn.addEventListener("click", () => {
      hideContextMenu();
      onClick();
    });
    menu.appendChild(btn);
  };

  addItem(t(isPinned ? "menu_unpin" : "menu_pin"), () =>
    invoke("toggle_pin", { address: dev.address })
  );
  addItem(t(isTrayTarget ? "menu_tray_auto" : "menu_tray_pin"), () =>
    invoke("set_tray_target", { address: isTrayTarget ? "" : dev.address })
  );

  if (dev.protocol !== "hid_24g") {
    const sep = document.createElement("div");
    sep.className = "ctx-sep";
    menu.appendChild(sep);

    addItem(t("menu_unpair"), () => invoke("unpair_device_cmd", { address: dev.address }), true);
  }

  menu.classList.remove("hidden");
  const mw = menu.offsetWidth || 184;
  const mh = menu.offsetHeight || 110;
  const x = Math.min(Math.max(8, event.clientX - mw + 12), window.innerWidth - mw - 8);
  const y = Math.min(Math.max(8, event.clientY + 6), window.innerHeight - mh - 8);
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
}

function hideContextMenu() {
  document.getElementById("context-menu").classList.add("hidden");
}

function renderAll() {
  renderChrome();
  renderPairedPage();
  renderScanPage();
}

function mountStaticIconsAndSwatches() {
  document.getElementById("btn-refresh").innerHTML = ICONS.refresh;
  document.getElementById("btn-pin").innerHTML = ICONS.pin;
  document.getElementById("btn-close").innerHTML = ICONS.close;
  document.getElementById("icon-search").innerHTML = ICONS.search;
  document.getElementById("icon-nav-home").innerHTML = ICONS.home;
  document.getElementById("icon-nav-nearby").innerHTML = ICONS.nearby;
  document.getElementById("icon-nav-settings").innerHTML = ICONS.settings;
  document.getElementById("icon-nav-win").innerHTML = ICONS.external;
  document.getElementById("icon-set-theme").innerHTML = ICONS.theme;
  document.getElementById("icon-set-accent").innerHTML = ICONS.droplet;
  document.getElementById("icon-set-lang").innerHTML = ICONS.globe;
  document.getElementById("icon-set-startup").innerHTML = ICONS.power;
  document.getElementById("icon-set-audio").innerHTML = ICONS.audio;
  document.getElementById("icon-set-lowbat").innerHTML = ICONS.bell;
  document.getElementById("icon-set-thresh").innerHTML = ICONS.battery;

  const swatchHost = document.getElementById("accent-swatches");
  swatchHost.innerHTML = "";
  for (const sw of ACCENT_SWATCHES) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "swatch-btn";
    b.dataset.val = sw.key;
    b.style.background = sw.hex;
    b.addEventListener("click", () => {
      invoke("update_config", { patch: { accent_color: sw.key } });
    });
    swatchHost.appendChild(b);
  }
}

function bindEvents() {
  mountStaticIconsAndSwatches();

  document.addEventListener("click", hideContextMenu);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hideContextMenu();
      invoke("hide_flyout");
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      document.getElementById("search-input").focus();
    }
  });

  // Search box
  const searchInput = document.getElementById("search-input");
  const searchClear = document.getElementById("btn-search-clear");
  searchInput.addEventListener("input", () => {
    searchQuery = searchInput.value.trim();
    searchClear.classList.toggle("hidden", !searchQuery);
    if (activePage === 2 && searchQuery) switchPage(0);
    renderPairedPage();
    renderScanPage();
  });
  searchClear.addEventListener("click", () => {
    searchInput.value = "";
    searchQuery = "";
    searchClear.classList.add("hidden");
    renderPairedPage();
    renderScanPage();
  });

  // Sidebar navigation
  document.getElementById("nav-home").addEventListener("click", () => switchPage(0));
  document.getElementById("nav-nearby").addEventListener("click", () => {
    switchPage(1);
    if (!state.is_scanning && state.scan_results.length === 0) {
      invoke("start_scan");
    }
  });
  document.getElementById("nav-settings").addEventListener("click", () => switchPage(2));
  document.getElementById("btn-sys-settings").addEventListener("click", () =>
    invoke("open_windows_bt_settings")
  );

  // Titlebar controls
  document.getElementById("btn-refresh").addEventListener("click", () => {
    showBanner(t("msg_refreshing"), false);
    invoke("refresh_devices");
  });
  document.getElementById("btn-pin").addEventListener("click", () => {
    invoke("update_config", { patch: { pin_flyout_window: !state.config.pin_flyout_window } });
  });
  document.getElementById("btn-close").addEventListener("click", () => invoke("hide_flyout"));
  document.getElementById("sw-radio").addEventListener("click", () => {
    invoke("toggle_radio", { enabled: state.radio_on === false });
  });

  // Settings controls
  document.querySelectorAll("#theme-cards .theme-card").forEach((card) => {
    card.addEventListener("click", () => {
      invoke("update_config", { patch: { theme_mode: card.dataset.val } });
    });
  });

  document.querySelectorAll("#seg-lang .seg-opt").forEach((btn) => {
    btn.addEventListener("click", () => {
      invoke("update_config", { patch: { language: btn.dataset.val } });
    });
  });

  document.getElementById("sw-autostart").addEventListener("click", () => {
    invoke("set_autostart", { enabled: !state.config.launch_at_startup });
  });
  document.getElementById("sw-auto-audio").addEventListener("click", () => {
    invoke("update_config", {
      patch: { auto_switch_audio_output: !state.config.auto_switch_audio_output },
    });
  });
  document.getElementById("sw-low-bat").addEventListener("click", () => {
    invoke("update_config", { patch: { low_battery_notify: !state.config.low_battery_notify } });
  });
  document.getElementById("btn-thresh-dec").addEventListener("click", () => {
    invoke("update_config", {
      patch: { low_battery_threshold: Math.max(10, state.config.low_battery_threshold - 5) },
    });
  });
  document.getElementById("btn-thresh-inc").addEventListener("click", () => {
    invoke("update_config", {
      patch: { low_battery_threshold: Math.min(50, state.config.low_battery_threshold + 5) },
    });
  });
}

async function init() {
  bindEvents();
  await listen("state-snapshot", (event) => {
    state = event.payload;
    renderAll();
  });
  await listen("status-message", (event) => {
    const { message, is_error } = event.payload;
    showBanner(message, is_error);
  });
  await listen("open-scan-tab", () => switchPage(1));
  await listen("open-paired-tab", () => switchPage(0));

  try {
    state = await invoke("get_initial_state");
    renderAll();
  } catch (err) {
    console.error("Failed to load initial state:", err);
  }
}

document.addEventListener("DOMContentLoaded", init);
