"""BlueSnap Windows 11 native DWM flyout (4px grid, graphite precision chrome, live bilingual UI)."""

from __future__ import annotations

import os
import time
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from bluesnap.config import ConfigStore, build_startup_command
from bluesnap.core.service import BlueSnapService
from bluesnap.i18n import resolve_language, tr
from bluesnap.models import BluetoothDeviceInfo, DiscoveredDevice
from bluesnap.ui.theme import (
    apply_dwm_window_chrome,
    build_stylesheet,
    current_palette,
)
from bluesnap.ui.widgets import (
    CompactSegmentedControl,
    NumericStepper,
    PairedDeviceCard,
    ScanDeviceCard,
    StatusLedDot,
    ToggleSwitch,
    VectorIconButton,
    make_check_icon,
)

WM_POWERBROADCAST = 0x0218
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007


class BlueSnapFlyout(QWidget):
    """Native Windows 11 opaque DWM-rounded quick flyout on a strict 4px grid."""

    theme_changed = Signal(object)     # ThemePalette
    language_changed = Signal(str)     # "zh" | "en"
    autostart_changed = Signal(bool)

    WIDTH = 416
    HEIGHT = 544

    def __init__(self, service: BlueSnapService, config_store: ConfigStore) -> None:
        super().__init__(None)
        self.service = service
        self.config_store = config_store
        self.palette = current_palette(config_store.config.theme_mode)
        self.lang = resolve_language(config_store.config.language)

        self._devices: list[BluetoothDeviceInfo] = []
        self._scan_results: list[DiscoveredDevice] = []
        self._last_hide_ts: float = 0.0
        self._pinned_window = config_store.config.pin_flyout_window
        self._radio_on: bool = True
        self._settings_rows: list[tuple[QLabel, QLabel, str, str]] = []

        self.setWindowTitle("BlueSnap")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFixedSize(self.WIDTH, self.HEIGHT)

        self._build_ui()
        self._apply_theme()
        self._apply_language()
        self._bind_signals()

    def _t(self, key: str, **kwargs) -> str:
        return tr(key, self.lang, **kwargs)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.root_frame = QFrame()
        self.root_frame.setObjectName("FlyoutRoot")
        outer.addWidget(self.root_frame)

        layout = QVBoxLayout(self.root_frame)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(12)

        # ---- Header Bar (32px uniform controls on 4px grid) ----
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        title = QLabel("BlueSnap")
        title.setObjectName("BrandTitle")
        header.addWidget(title)

        self.header_led = StatusLedDot(False, self.palette)
        header.addWidget(self.header_led, 0, Qt.AlignVCenter)

        self.conn_meta = QLabel("")
        self.conn_meta.setObjectName("LiveMeta")
        header.addWidget(self.conn_meta)

        header.addStretch(1)

        icon_group = QHBoxLayout()
        icon_group.setContentsMargins(0, 0, 0, 0)
        icon_group.setSpacing(4)

        self.refresh_btn = VectorIconButton("refresh", self.palette, size=32)
        self.refresh_btn.clicked.connect(self._on_manual_refresh)
        icon_group.addWidget(self.refresh_btn)

        self.pin_btn = VectorIconButton("pin", self.palette, size=32)
        self.pin_btn.setProperty("active", "true" if self._pinned_window else "false")
        self.pin_btn.clicked.connect(self._toggle_window_pin)
        icon_group.addWidget(self.pin_btn)

        self.settings_btn = VectorIconButton("settings", self.palette, size=32)
        self.settings_btn.clicked.connect(self._toggle_settings_view)
        icon_group.addWidget(self.settings_btn)

        header.addLayout(icon_group)

        self.radio_switch = ToggleSwitch(self.palette, checked=True)
        self.radio_switch.toggled.connect(self.service.toggle_radio)
        header.addWidget(self.radio_switch, 0, Qt.AlignVCenter)

        layout.addLayout(header)

        # ---- Segmented Navigation Bar (36px tall, 8px outer / 6px inner radius) ----
        seg_bar = QFrame()
        seg_bar.setObjectName("SegmentedBar")
        seg_bar.setFixedHeight(36)
        seg_layout = QHBoxLayout(seg_bar)
        seg_layout.setContentsMargins(2, 2, 2, 2)
        seg_layout.setSpacing(4)

        self.tab_paired = QPushButton("")
        self.tab_paired.setObjectName("TabBtn")
        self.tab_paired.setFixedHeight(30)
        self.tab_paired.setCursor(Qt.PointingHandCursor)
        self.tab_paired.clicked.connect(lambda: self._switch_page(0))
        seg_layout.addWidget(self.tab_paired, 1)

        self.tab_scan = QPushButton("")
        self.tab_scan.setObjectName("TabBtn")
        self.tab_scan.setFixedHeight(30)
        self.tab_scan.setCursor(Qt.PointingHandCursor)
        self.tab_scan.clicked.connect(self._open_scan_tab)
        seg_layout.addWidget(self.tab_scan, 1)

        layout.addWidget(seg_bar)

        # ---- Inline Status Feedback Banner ----
        self.status_banner = QLabel("")
        self.status_banner.setObjectName("StatusBanner")
        self.status_banner.setWordWrap(True)
        self.status_banner.hide()
        layout.addWidget(self.status_banner)

        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(self.status_banner.hide)

        # ---- Stacked Content Pages ----
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.paired_page = self._build_paired_page()
        self.stack.addWidget(self.paired_page)

        self.scan_page = self._build_scan_page()
        self.stack.addWidget(self.scan_page)

        self.settings_page = self._build_settings_page()
        self.stack.addWidget(self.settings_page)

        # ---- Footer Bar ----
        footer_div = QFrame()
        footer_div.setFixedHeight(1)
        footer_div.setStyleSheet(f"background-color: {self.palette.border}; border: none;")
        self.footer_div = footer_div
        layout.addWidget(footer_div)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)

        self.footer_led = StatusLedDot(True, self.palette)
        footer.addWidget(self.footer_led, 0, Qt.AlignVCenter)

        self.footer_status = QLabel("")
        self.footer_status.setObjectName("MonoMeta")
        footer.addWidget(self.footer_status)

        footer.addStretch(1)

        self.sys_bt_btn = QPushButton("")
        self.sys_bt_btn.setObjectName("FooterLink")
        self.sys_bt_btn.setCursor(Qt.PointingHandCursor)
        self.sys_bt_btn.clicked.connect(lambda: os.startfile("ms-settings:bluetooth"))
        footer.addWidget(self.sys_bt_btn)
        layout.addLayout(footer)

        self._switch_page(0)

    def _make_clean_scroll(self) -> tuple[QScrollArea, QWidget, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)

        container = QWidget()
        container.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(0, 0, 4, 0)
        vbox.setSpacing(8)
        vbox.addStretch(1)

        scroll.setWidget(container)
        return scroll, container, vbox

    def _build_paired_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        scroll, self.paired_container, self.paired_list_layout = self._make_clean_scroll()
        v.addWidget(scroll, 1)
        return page

    def _build_scan_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)

        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(0, 0, 0, 0)
        ctrl.setSpacing(8)

        self.scan_toggle_btn = QPushButton("")
        self.scan_toggle_btn.setObjectName("PrimaryPill")
        self.scan_toggle_btn.setFixedHeight(32)
        self.scan_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.scan_toggle_btn.clicked.connect(self._toggle_scan)
        ctrl.addWidget(self.scan_toggle_btn)

        self.filter_unnamed_btn = QPushButton("")
        self.filter_unnamed_btn.setObjectName("ChipBtn")
        self.filter_unnamed_btn.setFixedHeight(32)
        self.filter_unnamed_btn.setIconSize(QSize(12, 12))
        self.filter_unnamed_btn.setCursor(Qt.PointingHandCursor)
        self.filter_unnamed_btn.clicked.connect(self._toggle_hide_unnamed)
        ctrl.addWidget(self.filter_unnamed_btn)

        ctrl.addStretch(1)

        self.scan_count_lbl = QLabel("")
        self.scan_count_lbl.setObjectName("MonoMeta")
        ctrl.addWidget(self.scan_count_lbl)

        v.addLayout(ctrl)

        scroll, self.scan_container, self.scan_list_layout = self._make_clean_scroll()
        v.addWidget(scroll, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        cfg = self.config_store.config
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        scroll, _cont, sl = self._make_clean_scroll()
        self._settings_desc_labels: list[QLabel] = []

        def _row(title_key: str, desc_key: str, right_widget: QWidget) -> QFrame:
            card = QFrame()
            card.setObjectName("DeviceCard")
            h = QHBoxLayout(card)
            h.setContentsMargins(16, 10, 16, 10)
            h.setSpacing(12)
            left = QVBoxLayout()
            left.setSpacing(2)
            t = QLabel("")
            t.setStyleSheet("font-weight: 500; font-size: 13px;")
            d = QLabel("")
            d.setStyleSheet(f"color: {self.palette.text_muted}; font-size: 11.5px;")
            d.setWordWrap(True)
            self._settings_desc_labels.append(d)
            self._settings_rows.append((t, d, title_key, desc_key))
            left.addWidget(t)
            left.addWidget(d)
            h.addLayout(left, 1)
            h.addWidget(right_widget, 0, Qt.AlignVCenter)
            return card

        self.sw_autostart = ToggleSwitch(self.palette, checked=cfg.launch_at_startup)
        self.sw_autostart.toggled.connect(self.set_autostart)
        sl.insertWidget(0, _row("set_autostart_title", "set_autostart_desc", self.sw_autostart))

        self.seg_lang = CompactSegmentedControl(
            [("自动", "system"), ("中文", "zh"), ("EN", "en")],
            current=cfg.language,
        )
        self.seg_lang.value_changed.connect(self._on_language_mode_changed)
        sl.insertWidget(1, _row("set_lang_title", "set_lang_desc", self.seg_lang))

        self.seg_theme = CompactSegmentedControl(
            [("系统", "system"), ("深色", "dark"), ("浅色", "light")],
            current=cfg.theme_mode,
        )
        self.seg_theme.value_changed.connect(self._on_theme_mode_changed)
        sl.insertWidget(2, _row("set_theme_title", "set_theme_desc", self.seg_theme))

        self.sw_auto_audio = ToggleSwitch(self.palette, checked=cfg.auto_switch_audio_output)
        self.sw_auto_audio.toggled.connect(self._on_auto_audio_toggled)
        sl.insertWidget(3, _row("set_audio_title", "set_audio_desc", self.sw_auto_audio))

        self.sw_low_bat = ToggleSwitch(self.palette, checked=cfg.low_battery_notify)
        self.sw_low_bat.toggled.connect(self._on_low_bat_toggled)
        sl.insertWidget(4, _row("set_lowbat_title", "set_lowbat_desc", self.sw_low_bat))

        self.stepper_threshold = NumericStepper(
            value=cfg.low_battery_threshold,
            minimum=10,
            maximum=50,
            step=5,
            suffix="%",
        )
        self.stepper_threshold.value_changed.connect(self._on_threshold_changed)
        sl.insertWidget(5, _row("set_threshold_title", "set_threshold_desc", self.stepper_threshold))

        v.addWidget(scroll, 1)

        self.back_btn = QPushButton("")
        self.back_btn.setObjectName("SecondaryPill")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFixedHeight(34)
        self.back_btn.clicked.connect(lambda: self._switch_page(0))
        v.addWidget(self.back_btn)
        return page

    def _apply_theme(self) -> None:
        self.setStyleSheet(build_stylesheet(self.palette))
        self.footer_div.setStyleSheet(f"background-color: {self.palette.border}; border: none;")
        self.header_led.set_state(any(d.is_connected for d in self._devices), self.palette)
        self.footer_led.set_state(self._radio_on, self.palette)
        for d_lbl in self._settings_desc_labels:
            d_lbl.setStyleSheet(f"color: {self.palette.text_muted}; font-size: 11.5px;")
        for btn in (self.refresh_btn, self.pin_btn, self.settings_btn):
            btn.set_palette(self.palette)
        for sw in (self.radio_switch, self.sw_autostart, self.sw_auto_audio, self.sw_low_bat):
            sw.set_palette(self.palette)
        self._sync_filter_unnamed_btn()
        if self.isVisible():
            apply_dwm_window_chrome(int(self.winId()), self.palette)

    def _sync_filter_unnamed_btn(self) -> None:
        active = bool(self.config_store.config.hide_unnamed_scan)
        self.filter_unnamed_btn.setProperty("active", "true" if active else "false")
        self.filter_unnamed_btn.setIcon(
            make_check_icon(self.palette.primary_btn_text, 12) if active else QIcon()
        )
        self.filter_unnamed_btn.style().unpolish(self.filter_unnamed_btn)
        self.filter_unnamed_btn.style().polish(self.filter_unnamed_btn)
        self.filter_unnamed_btn.update()

    def _apply_language(self) -> None:
        self.refresh_btn.setToolTip(self._t("tip_refresh"))
        self.pin_btn.setToolTip(self._t("tip_pin"))
        self.settings_btn.setToolTip(self._t("tip_settings"))
        self.radio_switch.setToolTip(self._t("tip_radio"))

        if self._devices:
            connected_cnt = sum(1 for d in self._devices if d.is_connected)
            self.conn_meta.setText(
                self._t("connected_count", n=connected_cnt) if connected_cnt else self._t("not_connected")
            )
            self.tab_paired.setText(self._t("tab_paired", n=len(self._devices)))
        else:
            self.conn_meta.setText(self._t("loading"))
            self.tab_paired.setText(self._t("tab_paired_plain"))

        self.tab_scan.setText(self._t("tab_nearby"))
        self.footer_status.setText(self._t("bt_on" if self._radio_on else "bt_off"))
        self.sys_bt_btn.setText(self._t("sys_settings"))

        # Scan controls
        if self.service.is_scanning:
            self.scan_toggle_btn.setText(self._t("scan_stop"))
        else:
            self.scan_toggle_btn.setText(self._t("scan_rescan" if self._scan_results else "scan_start"))
        self.filter_unnamed_btn.setText(self._t("scan_hide_unnamed"))
        self._update_scan_count()

        # Settings rows & segmented controls
        for t_lbl, d_lbl, t_key, d_key in self._settings_rows:
            t_lbl.setText(self._t(t_key))
            d_lbl.setText(self._t(d_key))
        self.seg_lang.set_labels(
            {
                "system": self._t("lang_system"),
                "zh": self._t("lang_zh"),
                "en": self._t("lang_en"),
            }
        )
        self.seg_theme.set_labels(
            {
                "system": self._t("theme_system"),
                "dark": self._t("theme_dark"),
                "light": self._t("theme_light"),
            }
        )
        self.back_btn.setText(self._t("btn_back"))

    def _bind_signals(self) -> None:
        self.service.devices_updated.connect(self._render_paired_devices)
        self.service.scan_results_updated.connect(self._render_scan_results)
        self.service.scan_state_changed.connect(self._on_scan_state_changed)
        self.service.radio_state_changed.connect(self._on_radio_state_changed)
        self.service.status_message.connect(self._show_status)

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.tab_paired.setProperty("active", "true" if idx == 0 else "false")
        self.tab_scan.setProperty("active", "true" if idx == 1 else "false")
        self.settings_btn.setProperty("active", "true" if idx == 2 else "false")
        for w in (self.tab_paired, self.tab_scan, self.settings_btn):
            w.style().unpolish(w)
            w.style().polish(w)
            w.update()

    def _open_scan_tab(self) -> None:
        self._switch_page(1)
        if not self.service.is_scanning and not self._scan_results:
            self.service.start_scan()

    def _toggle_settings_view(self) -> None:
        if self.stack.currentIndex() != 2:
            reg = self.config_store.is_startup_registry_enabled()
            if reg is not None:
                self.config_store.config.launch_at_startup = reg
                self.sw_autostart.setChecked(reg, animate=False)
            self._switch_page(2)
        else:
            self._switch_page(0)

    def _toggle_window_pin(self) -> None:
        self._pinned_window = not self._pinned_window
        self.config_store.config.pin_flyout_window = self._pinned_window
        self.config_store.save()
        self.pin_btn.setProperty("active", "true" if self._pinned_window else "false")
        self.pin_btn.style().unpolish(self.pin_btn)
        self.pin_btn.style().polish(self.pin_btn)
        self.pin_btn.update()

    def _on_manual_refresh(self) -> None:
        self.service.battery_monitor.reset_backoff()
        self.service.refresh_devices(allow_gatt=True)
        self._show_status(self._t("msg_refreshing"), False)

    def _toggle_scan(self) -> None:
        if self.service.is_scanning:
            self.service.stop_scan()
        else:
            self._scan_results = []
            self._render_scan_results([])
            self.service.start_scan()

    def _toggle_hide_unnamed(self) -> None:
        cfg = self.config_store.config
        cfg.hide_unnamed_scan = not cfg.hide_unnamed_scan
        self.config_store.save()
        self._sync_filter_unnamed_btn()
        self._render_scan_results(self._scan_results)

    def _on_scan_state_changed(self, scanning: bool) -> None:
        if scanning:
            self.scan_toggle_btn.setText(self._t("scan_stop"))
            self.scan_toggle_btn.setObjectName("SecondaryPill")
            self.scan_count_lbl.setText(self._t("scan_scanning"))
        else:
            self.scan_toggle_btn.setText(self._t("scan_rescan"))
            self.scan_toggle_btn.setObjectName("PrimaryPill")
            self._update_scan_count()
        self.scan_toggle_btn.style().unpolish(self.scan_toggle_btn)
        self.scan_toggle_btn.style().polish(self.scan_toggle_btn)

    def _on_radio_state_changed(self, state: bool | None) -> None:
        if state is not None:
            self._radio_on = bool(state)
            self.radio_switch.setChecked(self._radio_on, animate=True)
            self.footer_led.set_state(self._radio_on, self.palette)
            self.footer_status.setText(self._t("bt_on" if self._radio_on else "bt_off"))

    def _show_status(self, message: str, is_error: bool) -> None:
        self.status_banner.setText(message)
        self.status_banner.setProperty("error", "true" if is_error else "false")
        self.status_banner.style().unpolish(self.status_banner)
        self.status_banner.style().polish(self.status_banner)
        self.status_banner.show()
        self._banner_timer.start(4500)

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count() > 1:
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _make_card(self, dev: BluetoothDeviceInfo) -> PairedDeviceCard:
        cfg = self.config_store.config
        card = PairedDeviceCard(
            device=dev,
            is_pinned=cfg.is_pinned(dev.address),
            is_tray_target=(cfg.tray_device_address == dev.address),
            palette=self.palette,
            lang=self.lang,
        )
        card.toggle_connect_clicked.connect(self.service.toggle_connection)
        card.toggle_pin_clicked.connect(self.service.toggle_pin)
        card.set_tray_target_clicked.connect(self.service.set_tray_target_device)
        card.unpair_clicked.connect(self.service.unpair_device)
        card.anc_mode_clicked.connect(self.service.set_anc_mode)
        return card

    def _render_paired_devices(self, devices: list[BluetoothDeviceInfo]) -> None:
        self._devices = devices
        self._clear_layout(self.paired_list_layout)

        connected = [d for d in devices if d.is_connected]
        idle = [d for d in devices if not d.is_connected]

        self.header_led.set_state(len(connected) > 0, self.palette)
        self.conn_meta.setText(
            self._t("connected_count", n=len(connected)) if connected else self._t("not_connected")
        )
        self.tab_paired.setText(self._t("tab_paired", n=len(devices)))

        if not devices:
            empty = QLabel(self._t("empty_paired"))
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {self.palette.text_muted}; padding: 48px 16px;")
            self.paired_list_layout.insertWidget(0, empty)
            return

        pos = 0
        for dev in connected:
            self.paired_list_layout.insertWidget(pos, self._make_card(dev))
            pos += 1

        if connected and idle:
            sec_lbl = QLabel(self._t("section_disconnected", n=len(idle)))
            sec_lbl.setObjectName("SectionLabel")
            sec_lbl.setContentsMargins(0, 8, 0, 0)
            self.paired_list_layout.insertWidget(pos, sec_lbl)
            pos += 1

        for dev in idle:
            self.paired_list_layout.insertWidget(pos, self._make_card(dev))
            pos += 1

    def _render_scan_results(self, results: list[DiscoveredDevice]) -> None:
        self._scan_results = results
        self._clear_layout(self.scan_list_layout)

        hide_unnamed = self.config_store.config.hide_unnamed_scan
        visible = [d for d in results if not (hide_unnamed and d.is_unnamed)]
        self._update_scan_count()

        if not visible:
            msg = self._t("empty_scanning" if self.service.is_scanning else "empty_scan_idle")
            empty = QLabel(msg)
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {self.palette.text_muted}; padding: 48px 16px;")
            self.scan_list_layout.insertWidget(0, empty)
            return

        for idx, cand in enumerate(visible[:40]):
            card = ScanDeviceCard(cand, self.palette, self.lang)
            card.pair_clicked.connect(self.service.pair_device)
            self.scan_list_layout.insertWidget(idx, card)

    def _update_scan_count(self) -> None:
        total = len(self._scan_results)
        unnamed = sum(1 for d in self._scan_results if d.is_unnamed)
        shown = total - unnamed if self.config_store.config.hide_unnamed_scan else total
        if total == 0:
            self.scan_count_lbl.setText(self._t("scan_scanning") if self.service.is_scanning else "")
        elif self.config_store.config.hide_unnamed_scan and unnamed > 0:
            self.scan_count_lbl.setText(self._t("scan_count_hidden", shown=shown, hidden=unnamed))
        else:
            self.scan_count_lbl.setText(self._t("scan_count", total=total))

    # ---- Settings Handlers ----
    def _on_language_mode_changed(self, mode: str) -> None:
        self.config_store.config.language = mode
        self.config_store.save()
        self.lang = resolve_language(mode)
        self._apply_language()
        self._render_paired_devices(self._devices)
        self._render_scan_results(self._scan_results)
        self.language_changed.emit(self.lang)

    def _on_theme_mode_changed(self, mode: str) -> None:
        self.config_store.config.theme_mode = mode
        self.config_store.save()
        self.palette = current_palette(mode)
        self._apply_theme()
        self._render_paired_devices(self._devices)
        self._render_scan_results(self._scan_results)
        self.theme_changed.emit(self.palette)

    def _on_auto_audio_toggled(self, val: bool) -> None:
        self.config_store.config.auto_switch_audio_output = val
        self.config_store.save()

    def _on_low_bat_toggled(self, val: bool) -> None:
        self.config_store.config.low_battery_notify = val
        self.config_store.save()

    def _on_threshold_changed(self, val: int) -> None:
        self.config_store.config.low_battery_threshold = int(val)
        self.config_store.save()

    def set_autostart(self, enabled: bool) -> None:
        enabled = bool(enabled)
        ok = self.config_store.apply_startup_registry(enabled, build_startup_command())
        if ok:
            self.config_store.config.launch_at_startup = enabled
            self.config_store.save()
            self.sw_autostart.setChecked(enabled, animate=True)
            self.autostart_changed.emit(enabled)
            self._show_status(self._t("msg_autostart_on" if enabled else "msg_autostart_off"), False)
        else:
            self.sw_autostart.setChecked(not enabled, animate=False)
            self._show_status(self._t("msg_autostart_err"), True)

    # ---- Positioning, Auto-Hide & Wake Detection ----
    def show_above_tray(self, open_scan: bool = False) -> None:
        new_pal = current_palette(self.config_store.config.theme_mode)
        if new_pal.dark != self.palette.dark:
            self.palette = new_pal
            self._apply_theme()
            self._render_paired_devices(self._devices)
            self.theme_changed.emit(self.palette)

        if open_scan:
            self._open_scan_tab()
        else:
            self._switch_page(0)

        self._position_near_tray()
        self.show()
        apply_dwm_window_chrome(int(self.winId()), self.palette)
        self.raise_()
        self.activateWindow()
        self.service.refresh_devices(allow_gatt=True)

    def toggle_flyout(self) -> None:
        if self.isVisible():
            self.hide()
            self._last_hide_ts = time.monotonic()
            return
        if time.monotonic() - self._last_hide_ts < 0.25:
            return
        self.show_above_tray(open_scan=False)

    def _position_near_tray(self) -> None:
        cursor = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        margin = 12
        x = avail.right() - self.width() - margin
        y = avail.bottom() - self.height() - margin
        self.move(QPoint(max(avail.left() + margin, x), max(avail.top() + margin, y)))

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.ActivationChange:
            if not self.isActiveWindow() and not self._pinned_window and self.isVisible():
                if QApplication.activePopupWidget() is None:
                    self._last_hide_ts = time.monotonic()
                    self.hide()
        super().changeEvent(event)

    def nativeEvent(self, event_type, message):
        try:
            if event_type == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_POWERBROADCAST and msg.wParam in (
                    PBT_APMRESUMEAUTOMATIC,
                    PBT_APMRESUMESUSPEND,
                ):
                    self.service.on_power_resume()
        except Exception:
            pass
        return super().nativeEvent(event_type, message)
