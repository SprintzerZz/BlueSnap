"""Dynamic high-DPI Windows system tray icon with live battery badge and quick menu."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from bluesnap.core.service import BlueSnapService
from bluesnap.i18n import resolve_language, tr
from bluesnap.models import BluetoothDeviceInfo
from bluesnap.ui.theme import ThemePalette, battery_color, build_stylesheet


def render_tray_icon(
    battery_level: int | None,
    radio_on: bool | None,
    palette: ThemePalette,
) -> QIcon:
    """Render a crisp 64x64 high-DPI tray icon showing live battery ring + percentage."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)

    if radio_on is False:
        # Muted Bluetooth icon with slash
        pen = QPen(QColor("#8A8A8A"), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        _draw_bt_rune(p, size)
        p.setPen(QPen(QColor("#FF7B72"), 4.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(12, 12, 52, 52)
        p.end()
        return QIcon(pix)

    if battery_level is not None:
        lvl = max(0, min(100, int(battery_level)))
        ring_color = QColor(battery_color(lvl, palette))

        # Matte graphite backdrop circle for sharp tabular readout on light & dark taskbars
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 20, 21, 238))
        p.drawEllipse(QRectF(2, 2, size - 4, size - 4))

        # Background track ring
        track_rect = QRectF(6, 6, size - 12, size - 12)
        p.setPen(QPen(QColor(237, 237, 237, 38), 5.0, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(track_rect)

        # Active battery progress arc (starts at 12 o'clock, sweeps clockwise)
        span_angle = -int(round((lvl / 100.0) * 360.0 * 16.0))
        p.setPen(QPen(ring_color, 5.0, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(track_rect, 90 * 16, span_angle)

        # Crisp centered monospace battery number
        text = str(lvl)
        font = QFont("Cascadia Mono", 18 if len(text) >= 3 else 22, QFont.DemiBold)
        font.setStyleHint(QFont.Monospace)
        p.setFont(font)
        p.setPen(QColor("#EDEDED"))
        p.drawText(QRectF(0, 1, size, size), Qt.AlignCenter, text)
    else:
        # Quiet matte graphite circular Bluetooth mark
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1F1F22"))
        p.drawEllipse(QRectF(4, 4, size - 8, size - 8))
        p.setPen(QPen(QColor("#EDEDED"), 4.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        _draw_bt_rune(p, size)

    p.end()
    return QIcon(pix)


def _draw_bt_rune(p: QPainter, size: int) -> None:
    cx = size / 2.0
    path = QPainterPath()
    path.moveTo(cx - 10, 21)
    path.lineTo(cx + 11, 41)
    path.lineTo(cx, 50)
    path.lineTo(cx, 14)
    path.lineTo(cx + 11, 23)
    path.lineTo(cx - 10, 43)
    p.drawPath(path)


class BlueSnapTray(QObject):
    """System tray icon controller with dynamic battery icon, quick menu, and notifications."""

    toggle_flyout_requested = Signal()
    open_scan_requested = Signal()
    autostart_toggled = Signal(bool)
    quit_requested = Signal()

    def __init__(
        self,
        service: BlueSnapService,
        palette: ThemePalette,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self._palette = palette
        self._lang = resolve_language(service.config_store.config.language)
        self._devices: list[BluetoothDeviceInfo] = []
        self._radio_on: bool | None = True
        self._autostart_enabled: bool = service.config_store.config.launch_at_startup

        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(render_tray_icon(None, True, palette))
        self.tray.setToolTip("BlueSnap")

        self._menu = QMenu()
        self._menu.setStyleSheet(build_stylesheet(palette))
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._on_activated)

        self.service.devices_updated.connect(self._on_devices_updated)
        self.service.radio_state_changed.connect(self._on_radio_changed)
        self.service.low_battery_alert.connect(self._on_low_battery)

        self._rebuild_menu()
        self.tray.show()

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._menu.setStyleSheet(build_stylesheet(palette))
        self._update_icon_and_tooltip()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        self._update_icon_and_tooltip()
        self._rebuild_menu()

    def set_autostart_checked(self, enabled: bool) -> None:
        self._autostart_enabled = bool(enabled)
        self._rebuild_menu()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_flyout_requested.emit()

    def _on_devices_updated(self, devices: list[BluetoothDeviceInfo]) -> None:
        self._devices = devices
        self._update_icon_and_tooltip()
        self._rebuild_menu()

    def _on_radio_changed(self, radio_on: bool | None) -> None:
        self._radio_on = radio_on
        self._update_icon_and_tooltip()
        self._rebuild_menu()

    def _on_low_battery(self, name: str, level: int) -> None:
        self.tray.showMessage(
            tr("low_bat_title", self._lang),
            tr("low_bat_body", self._lang, name=name, level=level),
            QSystemTrayIcon.Warning,
            5000,
        )

    def _update_icon_and_tooltip(self) -> None:
        primary = self.service.pick_tray_battery_device()
        level = primary.battery.primary_level if (primary and primary.battery) else None
        self.tray.setIcon(render_tray_icon(level, self._radio_on, self._palette))

        if self._radio_on is False:
            self.tray.setToolTip(tr("tray_bt_off", self._lang))
            return

        lines: list[str] = ["BlueSnap"]
        connected = [d for d in self._devices if d.is_connected]
        if connected:
            case_lbl = tr("case_short", self._lang)
            for d in connected[:4]:
                short = d.battery.format_short(case_label=case_lbl) if d.battery else ""
                bat = f" ({short})" if short else ""
                lines.append(f"● {d.name}{bat}")
        else:
            lines.append(tr("tray_none", self._lang))
        self.tray.setToolTip("\n".join(lines))

    def _rebuild_menu(self) -> None:
        self._menu.clear()

        open_act = QAction(tr("tray_open", self._lang), self._menu)
        open_act.triggered.connect(self.toggle_flyout_requested.emit)
        self._menu.addAction(open_act)

        scan_act = QAction(tr("tray_scan", self._lang), self._menu)
        scan_act.triggered.connect(self.open_scan_requested.emit)
        self._menu.addAction(scan_act)

        self._menu.addSeparator()

        if self._devices:
            for dev in self._devices[:8]:
                dot = "●" if dev.is_connected else "○"
                bat = f"  [{dev.battery.format_short()}]" if (dev.battery and dev.battery.format_short()) else ""
                verb = tr("btn_disconnect" if dev.is_connected else "btn_connect", self._lang)
                act = QAction(f"{dot} {dev.name}{bat}  ({verb})", self._menu)
                mac = dev.address
                act.triggered.connect(lambda _checked=False, m=mac: self.service.toggle_connection(m))
                self._menu.addAction(act)
            self._menu.addSeparator()

        radio_text = tr("tray_turn_off" if self._radio_on else "tray_turn_on", self._lang)
        radio_act = QAction(radio_text, self._menu)
        radio_act.triggered.connect(lambda: self.service.toggle_radio(not bool(self._radio_on)))
        self._menu.addAction(radio_act)

        refresh_act = QAction(tr("tray_refresh", self._lang), self._menu)
        refresh_act.triggered.connect(lambda: self.service.refresh_devices(allow_gatt=True))
        self._menu.addAction(refresh_act)

        autostart_act = QAction(tr("tray_autostart", self._lang), self._menu)
        autostart_act.setCheckable(True)
        autostart_act.setChecked(self._autostart_enabled)
        autostart_act.triggered.connect(lambda checked: self.autostart_toggled.emit(bool(checked)))
        self._menu.addAction(autostart_act)

        self._menu.addSeparator()
        quit_act = QAction(tr("tray_quit", self._lang), self._menu)
        quit_act.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(quit_act)

    def hide(self) -> None:
        self.tray.hide()
