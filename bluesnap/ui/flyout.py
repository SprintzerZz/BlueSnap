"""BlueSnap Windows 11 native DWM flyout (4px grid, graphite precision chrome, calm hierarchy)."""

from __future__ import annotations

import os
import time
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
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
from bluesnap.models import BluetoothDeviceInfo, DiscoveredDevice
from bluesnap.ui.theme import (
    apply_dwm_window_chrome,
    build_stylesheet,
    current_palette,
)
from bluesnap.ui.widgets import (
    PairedDeviceCard,
    ScanDeviceCard,
    StatusLedDot,
    ToggleSwitch,
    VectorIconButton,
)

WM_POWERBROADCAST = 0x0218
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007


class BlueSnapFlyout(QWidget):
    """Native Windows 11 opaque DWM-rounded quick flyout on a strict 4px grid."""

    theme_changed = Signal(object)  # ThemePalette
    autostart_changed = Signal(bool)

    WIDTH = 416
    HEIGHT = 544

    def __init__(self, service: BlueSnapService, config_store: ConfigStore) -> None:
        super().__init__(None)
        self.service = service
        self.config_store = config_store
        self.palette = current_palette(config_store.config.theme_mode)

        self._devices: list[BluetoothDeviceInfo] = []
        self._scan_results: list[DiscoveredDevice] = []
        self._last_hide_ts: float = 0.0
        self._pinned_window = config_store.config.pin_flyout_window
        self._radio_on: bool = True

        self.setWindowTitle("BlueSnap")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setFixedSize(self.WIDTH, self.HEIGHT)

        self._build_ui()
        self._apply_theme()
        self._bind_signals()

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

        self.conn_meta = QLabel("正在读取")
        self.conn_meta.setObjectName("LiveMeta")
        header.addWidget(self.conn_meta)

        header.addStretch(1)

        icon_group = QHBoxLayout()
        icon_group.setContentsMargins(0, 0, 0, 0)
        icon_group.setSpacing(4)

        self.refresh_btn = VectorIconButton("refresh", self.palette, size=32)
        self.refresh_btn.setToolTip("刷新设备与电量")
        self.refresh_btn.clicked.connect(self._on_manual_refresh)
        icon_group.addWidget(self.refresh_btn)

        self.pin_btn = VectorIconButton("pin", self.palette, size=32)
        self.pin_btn.setToolTip("固定浮窗")
        self.pin_btn.setProperty("active", "true" if self._pinned_window else "false")
        self.pin_btn.clicked.connect(self._toggle_window_pin)
        icon_group.addWidget(self.pin_btn)

        self.settings_btn = VectorIconButton("settings", self.palette, size=32)
        self.settings_btn.setToolTip("设置")
        self.settings_btn.clicked.connect(self._toggle_settings_view)
        icon_group.addWidget(self.settings_btn)

        header.addLayout(icon_group)

        self.radio_switch = ToggleSwitch(self.palette, checked=True)
        self.radio_switch.setToolTip("蓝牙开关")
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

        self.tab_paired = QPushButton("已配对")
        self.tab_paired.setObjectName("TabBtn")
        self.tab_paired.setFixedHeight(30)
        self.tab_paired.setCursor(Qt.PointingHandCursor)
        self.tab_paired.clicked.connect(lambda: self._switch_page(0))
        seg_layout.addWidget(self.tab_paired, 1)

        self.tab_scan = QPushButton("附近设备")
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

        # ---- Footer Bar (quiet status + system settings link) ----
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

        self.footer_status = QLabel("蓝牙已开启")
        self.footer_status.setObjectName("MonoMeta")
        footer.addWidget(self.footer_status)

        footer.addStretch(1)

        sys_bt_btn = QPushButton("系统设置")
        sys_bt_btn.setObjectName("FooterLink")
        sys_bt_btn.setCursor(Qt.PointingHandCursor)
        sys_bt_btn.clicked.connect(lambda: os.startfile("ms-settings:bluetooth"))
        footer.addWidget(sys_bt_btn)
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

        self.scan_toggle_btn = QPushButton("扫描设备")
        self.scan_toggle_btn.setObjectName("PrimaryPill")
        self.scan_toggle_btn.setFixedHeight(32)
        self.scan_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.scan_toggle_btn.clicked.connect(self._toggle_scan)
        ctrl.addWidget(self.scan_toggle_btn)

        self.filter_unnamed_btn = QPushButton("隐藏无名设备")
        self.filter_unnamed_btn.setObjectName("ChipBtn")
        self.filter_unnamed_btn.setFixedHeight(32)
        self.filter_unnamed_btn.setCursor(Qt.PointingHandCursor)
        self.filter_unnamed_btn.setProperty(
            "active", "true" if self.config_store.config.hide_unnamed_scan else "false"
        )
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
        v.setSpacing(12)

        scroll, _cont, sl = self._make_clean_scroll()
        self._settings_desc_labels: list[QLabel] = []

        def _row(title: str, desc: str, right_widget: QWidget) -> QFrame:
            card = QFrame()
            card.setObjectName("DeviceCard")
            h = QHBoxLayout(card)
            h.setContentsMargins(16, 12, 16, 12)
            h.setSpacing(12)
            left = QVBoxLayout()
            left.setSpacing(4)
            t = QLabel(title)
            t.setStyleSheet("font-weight: 500; font-size: 13px;")
            d = QLabel(desc)
            d.setStyleSheet(f"color: {self.palette.text_muted}; font-size: 11.5px;")
            d.setWordWrap(True)
            self._settings_desc_labels.append(d)
            left.addWidget(t)
            left.addWidget(d)
            h.addLayout(left, 1)
            h.addWidget(right_widget, 0, Qt.AlignVCenter)
            return card

        self.sw_autostart = ToggleSwitch(self.palette, checked=cfg.launch_at_startup)
        self.sw_autostart.toggled.connect(self.set_autostart)
        sl.insertWidget(0, _row("开机静默自启动", "登录 Windows 后自动常驻托盘监控电量", self.sw_autostart))

        self.cmb_theme = QComboBox()
        self.cmb_theme.setFixedHeight(32)
        self.cmb_theme.addItem("跟随系统", "system")
        self.cmb_theme.addItem("深色模式", "dark")
        self.cmb_theme.addItem("浅色模式", "light")
        idx = self.cmb_theme.findData(cfg.theme_mode)
        self.cmb_theme.setCurrentIndex(max(0, idx))
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_mode_changed)
        sl.insertWidget(1, _row("外观主题", "跟随系统或手动固定深浅外观", self.cmb_theme))

        self.sw_auto_audio = ToggleSwitch(self.palette, checked=cfg.auto_switch_audio_output)
        self.sw_auto_audio.toggled.connect(self._on_auto_audio_toggled)
        sl.insertWidget(2, _row("自动切换音频输出", "耳机连接后设为 Windows 默认播放设备", self.sw_auto_audio))

        self.sw_low_bat = ToggleSwitch(self.palette, checked=cfg.low_battery_notify)
        self.sw_low_bat.toggled.connect(self._on_low_bat_toggled)
        sl.insertWidget(3, _row("低电量通知", "已连接设备低于阈值时弹出系统提醒", self.sw_low_bat))

        self.cmb_threshold = QComboBox()
        self.cmb_threshold.setFixedHeight(32)
        for pct in (10, 15, 20, 25, 30, 40):
            self.cmb_threshold.addItem(f"{pct}%", pct)
        th_idx = self.cmb_threshold.findData(cfg.low_battery_threshold)
        self.cmb_threshold.setCurrentIndex(th_idx if th_idx >= 0 else 2)
        self.cmb_threshold.currentIndexChanged.connect(self._on_threshold_changed)
        sl.insertWidget(4, _row("低电量阈值", "低于此电量时标红并触发提醒", self.cmb_threshold))

        v.addWidget(scroll, 1)

        back_btn = QPushButton("返回设备列表")
        back_btn.setObjectName("SecondaryPill")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setFixedHeight(36)
        back_btn.clicked.connect(lambda: self._switch_page(0))
        v.addWidget(back_btn)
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
        if self.isVisible():
            apply_dwm_window_chrome(int(self.winId()), self.palette)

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
        self._show_status("正在刷新设备状态与电量", False)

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
        self.filter_unnamed_btn.setProperty("active", "true" if cfg.hide_unnamed_scan else "false")
        self.filter_unnamed_btn.style().unpolish(self.filter_unnamed_btn)
        self.filter_unnamed_btn.style().polish(self.filter_unnamed_btn)
        self._render_scan_results(self._scan_results)

    def _on_scan_state_changed(self, scanning: bool) -> None:
        if scanning:
            self.scan_toggle_btn.setText("停止扫描")
            self.scan_toggle_btn.setObjectName("SecondaryPill")
            self.scan_count_lbl.setText("扫描中")
        else:
            self.scan_toggle_btn.setText("重新扫描")
            self.scan_toggle_btn.setObjectName("PrimaryPill")
            self._update_scan_count()
        self.scan_toggle_btn.style().unpolish(self.scan_toggle_btn)
        self.scan_toggle_btn.style().polish(self.scan_toggle_btn)

    def _on_radio_state_changed(self, state: bool | None) -> None:
        if state is not None:
            self._radio_on = bool(state)
            self.radio_switch.setChecked(self._radio_on, animate=True)
            self.footer_led.set_state(self._radio_on, self.palette)
            self.footer_status.setText("蓝牙已开启" if self._radio_on else "蓝牙已关闭")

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
                w.deleteLater()

    def _make_card(self, dev: BluetoothDeviceInfo) -> PairedDeviceCard:
        cfg = self.config_store.config
        card = PairedDeviceCard(
            device=dev,
            is_pinned=cfg.is_pinned(dev.address),
            is_tray_target=(cfg.tray_device_address == dev.address),
            palette=self.palette,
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
        self.conn_meta.setText(f"{len(connected)} 已连接" if connected else "未连接")
        self.tab_paired.setText(f"已配对 ({len(devices)})")

        if not devices:
            empty = QLabel("未找到已配对设备\n切换到「附近设备」扫描配对")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {self.palette.text_muted}; padding: 48px 16px;")
            self.paired_list_layout.insertWidget(0, empty)
            return

        pos = 0
        # Active connected devices first (prominent cards with telemetry & ANC rocker)
        for dev in connected:
            self.paired_list_layout.insertWidget(pos, self._make_card(dev))
            pos += 1

        # Clear grouping separation between active and idle paired devices
        if connected and idle:
            sec_lbl = QLabel(f"未连接 ({len(idle)})")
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
            msg = (
                "正在扫描附近的蓝牙设备"
                if self.service.is_scanning
                else "点击「扫描设备」搜索附近可配对的蓝牙设备"
            )
            empty = QLabel(msg)
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {self.palette.text_muted}; padding: 48px 16px;")
            self.scan_list_layout.insertWidget(0, empty)
            return

        for idx, cand in enumerate(visible[:40]):
            card = ScanDeviceCard(cand, self.palette)
            card.pair_clicked.connect(self.service.pair_device)
            self.scan_list_layout.insertWidget(idx, card)

    def _update_scan_count(self) -> None:
        total = len(self._scan_results)
        unnamed = sum(1 for d in self._scan_results if d.is_unnamed)
        shown = total - unnamed if self.config_store.config.hide_unnamed_scan else total
        if total == 0:
            self.scan_count_lbl.setText("扫描中" if self.service.is_scanning else "")
        elif self.config_store.config.hide_unnamed_scan and unnamed > 0:
            self.scan_count_lbl.setText(f"{shown} 台 · 隐藏 {unnamed}")
        else:
            self.scan_count_lbl.setText(f"{total} 台")

    # ---- Settings Handlers ----
    def _on_theme_mode_changed(self, _index: int) -> None:
        mode = str(self.cmb_theme.currentData() or "system")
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

    def _on_threshold_changed(self, _index: int) -> None:
        val = int(self.cmb_threshold.currentData() or 20)
        self.config_store.config.low_battery_threshold = val
        self.config_store.save()

    def set_autostart(self, enabled: bool) -> None:
        enabled = bool(enabled)
        ok = self.config_store.apply_startup_registry(enabled, build_startup_command())
        if ok:
            self.config_store.config.launch_at_startup = enabled
            self.config_store.save()
            self.sw_autostart.setChecked(enabled, animate=True)
            self.autostart_changed.emit(enabled)
            self._show_status("已开启开机静默自启动" if enabled else "已关闭开机自启动", False)
        else:
            self.sw_autostart.setChecked(not enabled, animate=False)
            self._show_status("写入自启动注册表失败，请检查权限", True)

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
