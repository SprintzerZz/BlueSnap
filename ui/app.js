// BlueSnap Tauri 2 Frontend Controller (zero-bundler vanilla ES6, 1.5px unified vector icons)

const invoke = (cmd, args = {}) => window.__TAURI__.core.invoke(cmd, args);
const listen = (ev, cb) => window.__TAURI__.event.listen(ev, cb);

const ICONS = {
  refresh: `<svg viewBox="0 0 18 18"><path d="M14.5 9a5.5 5.5 0 1 1-1.6-3.9"/><path d="M14.5 3.6v2.8h-2.8"/></svg>`,
  pin: `<svg viewBox="0 0 18 18"><path d="M7.2 3.8l7 7"/><path d="M8.5 5.1l-3.4 3.4 4.4 4.4 3.4-3.4"/><path d="M6.4 11.6L3.5 14.5"/></svg>`,
  settings: `<svg viewBox="0 0 18 18"><circle cx="9" cy="9" r="2.6"/><path d="M9 2.5v1.8M9 13.7v1.8M2.5 9h1.8M13.7 9h1.8M4.4 4.4l1.3 1.3M12.3 12.3l1.3 1.3M13.6 4.4l-1.3 1.3M5.7 12.3l-1.3 1.3"/></svg>`,
  more: `<svg viewBox="0 0 16 16" style="width:14px;height:14px;fill:currentColor;stroke:none"><circle cx="3.5" cy="8" r="1.2"/><circle cx="8" cy="8" r="1.2"/><circle cx="12.5" cy="8" r="1.2"/></svg>`,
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
    language: "system",
  },
  resolved_lang: "zh",
  resolved_dark: true,
};

let activePage = 0; // 0=paired, 1=nearby, 2=settings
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

function switchPage(idx) {
  activePage = idx;
  document.getElementById("page-paired").classList.toggle("active", idx === 0);
  document.getElementById("page-nearby").classList.toggle("active", idx === 1);
  document.getElementById("page-settings").classList.toggle("active", idx === 2);
  document.getElementById("tab-paired").classList.toggle("active", idx === 0);
  document.getElementById("tab-nearby").classList.toggle("active", idx === 1);
  document.getElementById("btn-settings").classList.toggle("active", idx === 2);
  hideContextMenu();
}

function setToggle(id, checked) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.toggle("checked", Boolean(checked));
  el.setAttribute("aria-checked", String(Boolean(checked)));
}

function renderChrome() {
  document.documentElement.setAttribute("data-theme", state.resolved_dark ? "dark" : "light");
  document.body.classList.toggle("lang-en", state.resolved_lang === "en");

  // Header tooltips & state
  const btnRefresh = document.getElementById("btn-refresh");
  const btnPin = document.getElementById("btn-pin");
  const btnSettings = document.getElementById("btn-settings");
  const swRadio = document.getElementById("sw-radio");

  btnRefresh.title = t("tip_refresh");
  btnPin.title = t("tip_pin");
  btnPin.classList.toggle("active", Boolean(state.config.pin_flyout_window));
  btnSettings.title = t("tip_settings");
  swRadio.title = t("tip_radio");

  const radioOn = state.radio_on !== false;
  setToggle("sw-radio", radioOn);

  const connectedCount = state.devices.filter((d) => d.state === "connected").length;
  document.getElementById("header-led").classList.toggle("on", connectedCount > 0);
  document.getElementById("conn-meta").textContent =
    connectedCount > 0 ? t("connected_count", { n: connectedCount }) : t("not_connected");

  document.getElementById("tab-paired").textContent = t("tab_paired", { n: state.devices.length });
  document.getElementById("tab-nearby").textContent = t("tab_nearby");

  // Footer
  document.getElementById("footer-led").classList.toggle("on", radioOn);
  document.getElementById("footer-status").textContent = t(radioOn ? "bt_on" : "bt_off");
  document.getElementById("btn-sys-settings").textContent = t("sys_settings");

  // Settings strings & values
  document.getElementById("set-grp-general").textContent = t("set_grp_general");
  document.getElementById("set-grp-audio").textContent = t("set_grp_audio");
  document.getElementById("set-autostart-title").textContent = t("set_autostart_title");
  document.getElementById("set-autostart-desc").textContent = t("set_autostart_desc");
  document.getElementById("set-lang-title").textContent = t("set_lang_title");
  document.getElementById("set-lang-desc").textContent = t("set_lang_desc");
  document.getElementById("set-theme-title").textContent = t("set_theme_title");
  document.getElementById("set-theme-desc").textContent = t("set_theme_desc");
  document.getElementById("set-audio-title").textContent = t("set_audio_title");
  document.getElementById("set-audio-desc").textContent = t("set_audio_desc");
  document.getElementById("set-lowbat-title").textContent = t("set_lowbat_title");
  document.getElementById("set-lowbat-desc").textContent = t("set_lowbat_desc");
  document.getElementById("set-threshold-title").textContent = t("set_threshold_title");
  document.getElementById("set-threshold-desc").textContent = t("set_threshold_desc");
  document.getElementById("btn-back").textContent = t("btn_back");

  setToggle("sw-autostart", state.config.launch_at_startup);
  setToggle("sw-auto-audio", state.config.auto_switch_audio_output);
  setToggle("sw-low-bat", state.config.low_battery_notify);

  const thresh = state.config.low_battery_threshold;
  document.getElementById("val-thresh").textContent = `${thresh}%`;
  document.getElementById("btn-thresh-dec").disabled = thresh <= 10;
  document.getElementById("btn-thresh-inc").disabled = thresh >= 50;

  const langLabels = { system: t("lang_system"), zh: t("lang_zh"), en: t("lang_en") };
  document.querySelectorAll("#seg-lang .seg-opt").forEach((btn) => {
    const val = btn.dataset.val;
    btn.textContent = langLabels[val];
    btn.classList.toggle("active", state.config.language === val);
  });

  const themeLabels = { system: t("theme_system"), dark: t("theme_dark"), light: t("theme_light") };
  document.querySelectorAll("#seg-theme .seg-opt").forEach((btn) => {
    const val = btn.dataset.val;
    btn.textContent = themeLabels[val];
    btn.classList.toggle("active", state.config.theme_mode === val);
  });
}

function ancLabelFor(mode, modes) {
  if (mode === "anc") return modes.includes("anc_light") ? t("anc_balanced") : t("anc_on");
  if (mode === "anc_light") return t("anc_light");
  if (mode === "transparency") return t("anc_aware");
  if (mode === "off") return t("anc_off");
  return mode;
}

function buildPairedCard(dev) {
  const isConn = dev.state === "connected";
  const isBusy = dev.state === "connecting" || dev.state === "disconnecting";
  const isPinned = state.config.pinned_addresses.includes(dev.address);
  const isTrayTarget = state.config.tray_device_address === dev.address;

  const card = document.createElement("div");
  card.className = `device-card${isConn ? " connected" : ""}`;

  // Top row
  const top = document.createElement("div");
  top.className = "card-top";

  const badge = document.createElement("div");
  badge.className = "category-badge";
  badge.innerHTML = ICONS[dev.category] || ICONS.other;
  top.appendChild(badge);

  const mid = document.createElement("div");
  mid.className = "card-mid";

  const nameRow = document.createElement("div");
  nameRow.className = "name-row";
  const nameEl = document.createElement("div");
  nameEl.className = "device-name";
  nameEl.textContent = dev.name;
  nameEl.title = `${dev.name}\n${dev.formatted_mac}`;
  nameRow.appendChild(nameEl);
  if (isPinned) {
    const pinMark = document.createElement("span");
    pinMark.className = "pin-mark";
    pinMark.title = t("tip_pinned");
    pinMark.innerHTML = ICONS.pin;
    nameRow.appendChild(pinMark);
  }
  mid.appendChild(nameRow);

  const metaRow = document.createElement("div");
  metaRow.className = "meta-row";
  if (isConn) {
    const led = document.createElement("span");
    led.className = "led-dot on";
    metaRow.appendChild(led);
  }

  const stText = document.createElement("span");
  stText.className = `status-text ${dev.state}`;
  stText.textContent = t(`status_${dev.state}`);
  metaRow.appendChild(stText);

  const protoLabel = dev.vendor_label || (dev.battery && dev.battery.protocol_label) || "";
  if (protoLabel && protoLabel !== "PnP") {
    const sep = document.createElement("span");
    sep.className = "meta-sep";
    sep.textContent = "·";
    metaRow.appendChild(sep);
    const pEl = document.createElement("span");
    pEl.className = "proto-label mono-meta";
    pEl.textContent = protoLabel;
    metaRow.appendChild(pEl);
  }

  // Single battery meter inline when non-TWS
  if (dev.battery && !hasTwsDetail(dev.battery) && primaryBatteryLevel(dev.battery) != null) {
    const lvl = primaryBatteryLevel(dev.battery);
    const sep = document.createElement("span");
    sep.className = "meta-sep";
    sep.textContent = "·";
    metaRow.appendChild(sep);

    const meter = document.createElement("span");
    meter.className = "single-bat";
    meter.title = t("battery_tip", { text: `${lvl}%` });
    const col = batteryColorVar(lvl);
    meter.innerHTML = `
      <span class="single-bat-track"><span class="single-bat-fill" style="width:${Math.max(12, lvl)}%;background:${col}"></span></span>
      <span class="single-bat-text${lvl <= state.config.low_battery_threshold ? " low" : ""}">${lvl}%</span>
      ${dev.battery.is_charging ? ICONS.bolt : ""}
    `;
    metaRow.appendChild(meter);
  }

  mid.appendChild(metaRow);
  top.appendChild(mid);

  // Actions
  const actions = document.createElement("div");
  actions.className = "card-actions";

  const moreBtn = document.createElement("button");
  moreBtn.className = "more-btn";
  moreBtn.type = "button";
  moreBtn.title = t("tip_more");
  moreBtn.innerHTML = ICONS.more;
  moreBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    openDeviceMenu(e, dev, isPinned, isTrayTarget);
  });
  actions.appendChild(moreBtn);

  const actBtn = document.createElement("button");
  actBtn.type = "button";
  actBtn.className = `pill-btn card-action-btn ${isConn ? "secondary" : "standard"}`;
  actBtn.disabled = isBusy;
  if (dev.state === "connecting") actBtn.textContent = t("btn_connecting");
  else if (dev.state === "disconnecting") actBtn.textContent = t("btn_disconnecting");
  else actBtn.textContent = isConn ? t("btn_disconnect") : t("btn_connect");
  actBtn.addEventListener("click", () => invoke("toggle_connection", { address: dev.address }));
  actions.appendChild(actBtn);

  top.appendChild(actions);
  card.appendChild(top);

  // Recessed TWS Battery Deck (L / R / Case)
  if (dev.battery && hasTwsDetail(dev.battery)) {
    const cells = [];
    if (dev.battery.left != null) cells.push({ label: "L", level: dev.battery.left, chg: dev.battery.left_charging });
    if (dev.battery.right != null) cells.push({ label: "R", level: dev.battery.right, chg: dev.battery.right_charging });
    if (dev.battery.case != null) cells.push({ label: t("case_short"), level: dev.battery.case, chg: dev.battery.case_charging });

    const deck = document.createElement("div");
    deck.className = "battery-deck";
    cells.forEach((cell, i) => {
      if (i > 0) {
        const div = document.createElement("div");
        div.className = "tws-divider";
        deck.appendChild(div);
      }
      const cEl = document.createElement("div");
      cEl.className = "tws-cell";
      const col = batteryColorVar(cell.level);
      const low = cell.level <= state.config.low_battery_threshold;
      cEl.innerHTML = `
        <div class="tws-cell-top">
          <span class="tws-label">${cell.label}</span>
          <span class="tws-val-wrap">
            <span class="tws-val${low ? " low" : ""}">${cell.level}%</span>
            ${cell.chg ? ICONS.bolt : ""}
          </span>
        </div>
        <div class="tws-bar-track">
          <div class="tws-bar-fill" style="width:${Math.max(4, cell.level)}%;background:${col}"></div>
        </div>
      `;
      deck.appendChild(cEl);
    });
    card.appendChild(deck);
  }

  // Recessed ANC Strip
  if (isConn && dev.supports_anc && dev.supported_anc_modes && dev.supported_anc_modes.length > 0) {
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

function renderPairedList() {
  const container = document.getElementById("paired-list");
  container.innerHTML = "";
  if (state.devices.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = t("empty_paired");
    container.appendChild(empty);
    return;
  }

  const connected = state.devices.filter((d) => d.state === "connected");
  const idle = state.devices.filter((d) => d.state !== "connected");

  for (const d of connected) {
    container.appendChild(buildPairedCard(d));
  }
  if (connected.length > 0 && idle.length > 0) {
    const sec = document.createElement("div");
    sec.className = "section-label";
    sec.textContent = t("section_disconnected", { n: idle.length });
    container.appendChild(sec);
  }
  for (const d of idle) {
    container.appendChild(buildPairedCard(d));
  }
}

function signalBarCount(rssi) {
  if (rssi == null) return 0;
  if (rssi >= -55) return 4;
  if (rssi >= -68) return 3;
  if (rssi >= -80) return 2;
  return 1;
}

function renderScanPage() {
  const scanBtn = document.getElementById("btn-scan-toggle");
  const hideBtn = document.getElementById("btn-hide-unnamed");
  const countLbl = document.getElementById("scan-count");

  if (state.is_scanning) {
    scanBtn.textContent = t("scan_stop");
    scanBtn.className = "pill-btn secondary";
  } else {
    scanBtn.textContent = state.scan_results.length > 0 ? t("scan_rescan") : t("scan_start");
    scanBtn.className = "pill-btn primary";
  }

  const hideUnnamed = Boolean(state.config.hide_unnamed_scan);
  hideBtn.textContent = t("scan_hide_unnamed");
  hideBtn.classList.toggle("active", hideUnnamed);

  const total = state.scan_results.length;
  const unnamed = state.scan_results.filter((d) => d.is_unnamed).length;
  const visible = hideUnnamed ? state.scan_results.filter((d) => !d.is_unnamed) : state.scan_results;

  if (total === 0) {
    countLbl.textContent = state.is_scanning ? t("scan_scanning") : "";
  } else if (hideUnnamed && unnamed > 0) {
    countLbl.textContent = t("scan_count_hidden", { shown: visible.length, hidden: unnamed });
  } else {
    countLbl.textContent = t("scan_count", { total });
  }

  const list = document.getElementById("scan-list");
  list.innerHTML = "";
  if (visible.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = t(state.is_scanning ? "empty_scanning" : "empty_scan_idle");
    list.appendChild(empty);
    return;
  }

  for (const cand of visible.slice(0, 40)) {
    const card = document.createElement("div");
    card.className = "device-card";

    const top = document.createElement("div");
    top.className = "card-top";

    const badge = document.createElement("div");
    badge.className = "category-badge";
    badge.innerHTML = ICONS[cand.category] || ICONS.other;
    top.appendChild(badge);

    const mid = document.createElement("div");
    mid.className = "card-mid";

    const proto = cand.protocol === "ble" ? "BLE" : cand.protocol === "dual" ? "Dual" : "Classic";
    const shortMac = cand.formatted_mac.length >= 5 ? cand.formatted_mac.slice(-5) : cand.formatted_mac;
    const rssiPart = cand.rssi != null ? ` · ${cand.rssi} dBm` : "";
    const metaText = cand.rssi != null ? `${proto} · ${cand.rssi} dBm · ${shortMac}` : `${proto} · ${cand.formatted_mac}`;
    const fullTip = `${cand.name}\n${proto} · ${cand.formatted_mac}${rssiPart}`;

    const nameEl = document.createElement("div");
    nameEl.className = "device-name";
    nameEl.textContent = cand.name;
    nameEl.title = fullTip;
    mid.appendChild(nameEl);

    const metaEl = document.createElement("div");
    metaEl.className = "mono-meta proto-label";
    metaEl.textContent = metaText;
    metaEl.title = fullTip;
    mid.appendChild(metaEl);

    top.appendChild(mid);

    // Signal bars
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
    top.appendChild(sig);

    const pairBtn = document.createElement("button");
    pairBtn.type = "button";
    pairBtn.className = "pill-btn primary";
    pairBtn.style.minWidth = state.resolved_lang === "en" ? "64px" : "56px";
    pairBtn.textContent = t("btn_pair");
    pairBtn.addEventListener("click", () => invoke("pair_device_cmd", { candidate: cand }));
    top.appendChild(pairBtn);

    card.appendChild(top);
    list.appendChild(card);
  }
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

  const sep = document.createElement("div");
  sep.className = "ctx-sep";
  menu.appendChild(sep);

  addItem(t("menu_unpair"), () => invoke("unpair_device_cmd", { address: dev.address }), true);

  menu.classList.remove("hidden");
  const mw = menu.offsetWidth || 180;
  const mh = menu.offsetHeight || 110;
  const x = Math.min(Math.max(8, event.clientX - mw + 12), 416 - mw - 8);
  const y = Math.min(Math.max(8, event.clientY + 6), 544 - mh - 8);
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
}

function hideContextMenu() {
  document.getElementById("context-menu").classList.add("hidden");
}

function renderAll() {
  renderChrome();
  renderPairedList();
  renderScanPage();
}

function bindEvents() {
  document.getElementById("btn-refresh").innerHTML = ICONS.refresh;
  document.getElementById("btn-pin").innerHTML = ICONS.pin;
  document.getElementById("btn-settings").innerHTML = ICONS.settings;

  document.addEventListener("click", hideContextMenu);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hideContextMenu();
      invoke("hide_flyout");
    }
  });

  document.getElementById("tab-paired").addEventListener("click", () => switchPage(0));
  document.getElementById("tab-nearby").addEventListener("click", () => {
    switchPage(1);
    if (!state.is_scanning && state.scan_results.length === 0) {
      invoke("start_scan");
    }
  });

  document.getElementById("btn-refresh").addEventListener("click", () => {
    showBanner(t("msg_refreshing"), false);
    invoke("refresh_devices");
  });

  document.getElementById("btn-pin").addEventListener("click", () => {
    invoke("update_config", { patch: { pin_flyout_window: !state.config.pin_flyout_window } });
  });

  document.getElementById("btn-settings").addEventListener("click", () => {
    switchPage(activePage === 2 ? 0 : 2);
  });

  document.getElementById("sw-radio").addEventListener("click", () => {
    const next = state.radio_on === false;
    invoke("toggle_radio", { enabled: next });
  });

  document.getElementById("btn-scan-toggle").addEventListener("click", () => {
    if (state.is_scanning) invoke("stop_scan");
    else invoke("start_scan");
  });

  document.getElementById("btn-hide-unnamed").addEventListener("click", () => {
    invoke("update_config", { patch: { hide_unnamed_scan: !state.config.hide_unnamed_scan } });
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
    const next = Math.max(10, state.config.low_battery_threshold - 5);
    invoke("update_config", { patch: { low_battery_threshold: next } });
  });

  document.getElementById("btn-thresh-inc").addEventListener("click", () => {
    const next = Math.min(50, state.config.low_battery_threshold + 5);
    invoke("update_config", { patch: { low_battery_threshold: next } });
  });

  document.querySelectorAll("#seg-lang .seg-opt").forEach((btn) => {
    btn.addEventListener("click", () => {
      invoke("update_config", { patch: { language: btn.dataset.val } });
    });
  });

  document.querySelectorAll("#seg-theme .seg-opt").forEach((btn) => {
    btn.addEventListener("click", () => {
      invoke("update_config", { patch: { theme_mode: btn.dataset.val } });
    });
  });

  document.getElementById("btn-back").addEventListener("click", () => switchPage(0));
  document.getElementById("btn-sys-settings").addEventListener("click", () =>
    invoke("open_windows_bt_settings")
  );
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
