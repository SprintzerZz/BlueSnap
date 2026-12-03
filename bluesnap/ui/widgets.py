"""Reusable Windows 11 Fluent widgets with crisp vector icons and overflow-safe layouts."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, Property, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bluesnap.models import (
    AncMode,
    BatteryInfo,
    BluetoothDeviceInfo,
    ConnectionState,
    DeviceCategory,
    DeviceProtocol,
    DiscoveredDevice,
)
from bluesnap.ui.theme import ThemePalette, battery_color


class ElidedLabel(QLabel):
    """Single-line QLabel that cleanly elides overflowing text without stretching parent layouts."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

    def setText(self, text: str) -> None:
        self._full_text = text
        super().setText(text)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, elided)


class VectorIconButton(QPushButton):
    """Crisp antialiased vector icon button (uniform stroke & scale across all DPIs)."""

    def __init__(
        self,
        icon_name: str,
        palette: ThemePalette,
        size: int = 30,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("", parent)
        self._icon_name = icon_name
        self._palette = palette
        self.setObjectName("IconBtn")
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        active = self.property("active") == "true"
        hovered = self.underMouse()
        color = QColor(
            self._palette.accent
            if active
            else (self._palette.text_primary if hovered else self._palette.text_secondary)
        )
        pen = QPen(color, 1.55, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self._icon_name == "refresh":
            r = 5.8
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 45 * 16, 290 * 16)
            # Arrowhead at top-right of arc
            ax = cx + r * math.cos(math.radians(45))
            ay = cy - r * math.sin(math.radians(45))
            p.drawLine(QPointF(ax, ay), QPointF(ax - 3.6, ay - 0.5))
            p.drawLine(QPointF(ax, ay), QPointF(ax + 0.5, ay - 3.6))
        elif self._icon_name == "pin":
            # Minimalist tilted pushpin glyph
            p.translate(cx, cy)
            p.rotate(45)
            p.drawRoundedRect(QRectF(-3.2, -5.8, 6.4, 5.2), 1.4, 1.4)
            p.drawLine(QPointF(-4.4, -0.6), QPointF(4.4, -0.6))
            p.drawLine(QPointF(0.0, -0.6), QPointF(0.0, 5.8))
        elif self._icon_name == "settings":
            # Crisp 6-tooth gear
            p.drawEllipse(QRectF(cx - 2.6, cy - 2.6, 5.2, 5.2))
            p.drawEllipse(QRectF(cx - 5.3, cy - 5.3, 10.6, 10.6))
            for deg in range(0, 360, 60):
                rad = math.radians(deg)
                x1, y1 = cx + 5.2 * math.cos(rad), cy + 5.2 * math.sin(rad)
                x2, y2 = cx + 6.9 * math.cos(rad), cy + 6.9 * math.sin(rad)
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        elif self._icon_name == "more":
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            for dx in (-4.2, 0.0, 4.2):
                p.drawEllipse(QRectF(cx + dx - 1.2, cy - 1.2, 2.4, 2.4))


class ToggleSwitch(QWidget):
    """Smooth Windows 11 Fluent pill toggle switch."""

    toggled = Signal(bool)

    def __init__(self, palette: ThemePalette, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._checked = checked
        self._offset = 1.0 if checked else 0.0
        self.setFixedSize(40, 20)
        self.setCursor(Qt.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool, animate: bool = True) -> None:
        checked = bool(checked)
        if self._checked == checked:
            return
        self._checked = checked
        target = 1.0 if checked else 0.0
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._offset = target
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.setChecked(not self._checked, animate=True)
            self.toggled.emit(self._checked)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        if self._checked:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self._palette.accent))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            knob_color = QColor(self._palette.accent_text)
        else:
            p.setPen(QPen(QColor(self._palette.border_strong), 1.3))
            p.setBrush(QColor(self._palette.surface_subtle))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            knob_color = QColor(self._palette.text_secondary)

        knob_d = 12.0
        x_start = 4.0
        x_end = self.width() - knob_d - 4.0
        x = x_start + (x_end - x_start) * self._offset
        y = (self.height() - knob_d) / 2.0
        p.setPen(Qt.NoPen)
        p.setBrush(knob_color)
        p.drawEllipse(QRectF(x, y, knob_d, knob_d))


class CategoryBadge(QWidget):
    """Crisp vector category icon inside a rounded circular badge."""

    def __init__(
        self,
        category: DeviceCategory,
        palette: ThemePalette,
        connected: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._category = category
        self._palette = palette
        self._connected = connected
        self.setFixedSize(36, 36)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        bg = QColor(self._palette.accent_soft if self._connected else self._palette.surface_subtle)
        fg = QColor(self._palette.accent if self._connected else self._palette.text_secondary)

        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawEllipse(QRectF(0, 0, 36, 36))

        pen = QPen(fg, 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cat = self._category
        if cat == DeviceCategory.HEADPHONES:
            p.drawArc(QRectF(10, 10, 16, 16), 0, 180 * 16)
            p.setBrush(fg)
            p.drawRoundedRect(QRectF(9, 17, 4, 8), 2, 2)
            p.drawRoundedRect(QRectF(23, 17, 4, 8), 2, 2)
        elif cat == DeviceCategory.EARBUDS:
            p.drawEllipse(QRectF(10, 12, 6, 6))
            p.drawLine(QPointF(13, 18), QPointF(13, 25))
            p.drawEllipse(QRectF(20, 12, 6, 6))
            p.drawLine(QPointF(23, 18), QPointF(23, 25))
        elif cat == DeviceCategory.SPEAKER:
            p.drawRoundedRect(QRectF(11, 8, 14, 20), 3, 3)
            p.drawEllipse(QRectF(15, 18, 6, 6))
            p.drawEllipse(QRectF(16.5, 11.5, 3, 3))
        elif cat == DeviceCategory.MOUSE:
            p.drawRoundedRect(QRectF(12, 9, 12, 18), 6, 6)
            p.drawLine(QPointF(18, 12), QPointF(18, 16))
        elif cat == DeviceCategory.KEYBOARD:
            p.drawRoundedRect(QRectF(8, 12, 20, 12), 2.5, 2.5)
            for x in (11, 15, 19, 23):
                p.drawPoint(QPointF(x, 16))
            p.drawLine(QPointF(13, 20), QPointF(23, 20))
        elif cat == DeviceCategory.CONTROLLER:
            p.drawRoundedRect(QRectF(9, 13, 18, 10), 4, 4)
            p.drawLine(QPointF(13, 18), QPointF(16, 18))
            p.drawLine(QPointF(14.5, 16.5), QPointF(14.5, 19.5))
            p.drawPoint(QPointF(22, 17))
            p.drawPoint(QPointF(24, 19))
        elif cat == DeviceCategory.PHONE:
            p.drawRoundedRect(QRectF(12, 8, 12, 20), 2.5, 2.5)
            p.drawLine(QPointF(16, 25), QPointF(20, 25))
        elif cat == DeviceCategory.WATCH:
            p.drawRoundedRect(QRectF(13, 12, 10, 12), 2.5, 2.5)
            p.drawLine(QPointF(15, 9), QPointF(21, 9))
            p.drawLine(QPointF(15, 27), QPointF(21, 27))
        else:
            path = QPainterPath()
            path.moveTo(14, 13)
            path.lineTo(22, 21)
            path.lineTo(18, 25)
            path.lineTo(18, 11)
            path.lineTo(22, 15)
            path.lineTo(14, 23)
            p.drawPath(path)


class BatteryPill(QWidget):
    """Compact battery gauge + exact percentage (and TWS L/R/Case detail if available)."""

    def __init__(self, battery: BatteryInfo, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._battery = battery
        self._palette = palette
        self._text = battery.format_short()
        self._level = battery.primary_level
        self._color = QColor(battery_color(self._level, palette))

        tip = f"电量: {self._text}"
        src_name = battery.protocol_label or battery.source.value
        if src_name:
            tip += f" · 协议: {src_name}"
        if battery.model_hint:
            tip += f" ({battery.model_hint})"
        if battery.is_charging:
            tip += " · 充电中"
        self.setToolTip(tip)

        font = QFont(self.font())
        font.setPointSize(9)
        font.setWeight(QFont.DemiBold)
        self.setFont(font)
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self._text)
        self.setFixedSize(max(56, text_w + 32), 20)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        bx, by, bw, bh = 1.0, 5.0, 18.0, 10.0
        p.setPen(QPen(self._color, 1.3))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 2.2, 2.2)

        p.setPen(Qt.NoPen)
        p.setBrush(self._color)
        p.drawRoundedRect(QRectF(bx + bw + 1.0, by + 3.0, 2.0, 4.0), 0.8, 0.8)

        if self._level is not None and self._level > 0:
            fill_w = max(2.0, (bw - 4.0) * (self._level / 100.0))
            p.drawRoundedRect(QRectF(bx + 2.0, by + 2.0, fill_w, bh - 4.0), 1.0, 1.0)

        p.setFont(self.font())
        p.setPen(self._color)
        p.drawText(
            QRectF(bx + bw + 6.0, 0, self.width() - (bx + bw + 6.0), self.height()),
            Qt.AlignVCenter | Qt.AlignLeft,
            self._text,
        )


class SignalBars(QWidget):
    """4-bar RSSI strength indicator for streaming scan results."""

    def __init__(self, rssi: int | None, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rssi = rssi
        self._palette = palette
        self.setFixedSize(22, 16)
        self.setToolTip(f"信号强度: {rssi} dBm" if rssi is not None else "信号强度未知")

    def _bars_active(self) -> int:
        if self._rssi is None:
            return 1
        if self._rssi >= -55:
            return 4
        if self._rssi >= -70:
            return 3
        if self._rssi >= -85:
            return 2
        return 1

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self._bars_active()
        heights = (4, 7, 10, 13)
        for i, h in enumerate(heights):
            color = QColor(self._palette.accent if i < active else self._palette.border_strong)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(1 + i * 5, 14 - h, 3.2, h), 1.2, 1.2)


class PairedDeviceCard(QFrame):
    """Overflow-safe Fluent card for a paired Bluetooth device with TWS battery & ANC strip."""

    toggle_connect_clicked = Signal(str)
    toggle_pin_clicked = Signal(str)
    set_tray_target_clicked = Signal(str)
    unpair_clicked = Signal(str)
    anc_mode_clicked = Signal(str, object)  # (mac, AncMode)

    def __init__(
        self,
        device: BluetoothDeviceInfo,
        is_pinned: bool,
        is_tray_target: bool,
        palette: ThemePalette,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.device = device
        self._is_pinned = is_pinned
        self._is_tray_target = is_tray_target
        self._palette = palette

        self.setObjectName("DeviceCard")
        self.setProperty("connected", "true" if device.is_connected else "false")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

        card_vbox = QVBoxLayout(self)
        card_vbox.setContentsMargins(12, 10, 12, 10)
        card_vbox.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)

        # Left vector category icon
        top_row.addWidget(CategoryBadge(device.category, palette, connected=device.is_connected), 0, Qt.AlignTop)

        # Middle info column (strictly overflow-safe via ElidedLabel)
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(3)

        # Row 1: Device Name (+ optional pin star)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(4)

        display_title = f"★ {device.name}" if is_pinned else device.name
        name_lbl = ElidedLabel(display_title)
        name_lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        name_lbl.setFixedHeight(20)
        name_lbl.setToolTip(f"{device.name}\nMAC: {device.formatted_mac}")
        name_row.addWidget(name_lbl, 1)
        mid.addLayout(name_row)

        # Row 2: Status + Vendor Tag + inline single-value battery
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)

        status_text, status_color = self._format_status()
        status_lbl = QLabel(status_text)
        status_lbl.setStyleSheet(f"color: {status_color}; font-size: 11.5px;")
        meta_row.addWidget(status_lbl)

        if device.vendor_label and device.vendor_label not in ("PnP", "BLE GATT"):
            vtag = QLabel(device.vendor_label)
            vtag.setObjectName("VendorTag")
            meta_row.addWidget(vtag)

        has_tws = bool(device.battery and device.battery.has_tws_detail)
        if device.battery is not None and device.battery.format_short() and not has_tws:
            meta_row.addWidget(BatteryPill(device.battery, palette))

        meta_row.addStretch(1)
        mid.addLayout(meta_row)

        top_row.addLayout(mid, 1)

        # Right actions: Crisp vector more menu + Connect/Disconnect pill
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)

        more_btn = VectorIconButton("more", palette, size=28)
        more_btn.setToolTip("更多操作 (置顶 / 设为托盘电量主设备 / 移除)")
        more_btn.clicked.connect(self._open_menu)
        actions.addWidget(more_btn)

        busy = device.state in (ConnectionState.CONNECTING, ConnectionState.DISCONNECTING)
        if device.state == ConnectionState.CONNECTING:
            btn_text = "连接中"
        elif device.state == ConnectionState.DISCONNECTING:
            btn_text = "断开中"
        elif device.is_connected:
            btn_text = "断开"
        else:
            btn_text = "连接"

        act_btn = QPushButton(btn_text)
        act_btn.setObjectName("SecondaryPill" if device.is_connected else "PrimaryPill")
        act_btn.setCursor(Qt.PointingHandCursor)
        act_btn.setEnabled(not busy)
        act_btn.setFixedSize(64, 30)
        act_btn.clicked.connect(lambda: self.toggle_connect_clicked.emit(self.device.address))
        actions.addWidget(act_btn)

        top_row.addLayout(actions)
        card_vbox.addLayout(top_row)

        # Dedicated TWS multi-part battery row (full card width -> never clips or squeezes buttons!)
        if has_tws and device.battery is not None:
            tws_row = QHBoxLayout()
            tws_row.setContentsMargins(46, 0, 0, 0)
            tws_row.addWidget(BatteryPill(device.battery, palette))
            tws_row.addStretch(1)
            card_vbox.addLayout(tws_row)

        # Inline 1-click ANC control bar for connected vendor-protocol headphones/earbuds
        if device.is_connected and device.supports_anc and device.supported_anc_modes:
            anc_bar = QFrame()
            anc_bar.setObjectName("AncStrip")
            anc_layout = QHBoxLayout(anc_bar)
            anc_layout.setContentsMargins(3, 3, 3, 3)
            anc_layout.setSpacing(3)

            has_light = AncMode.ANC_LIGHT in device.supported_anc_modes
            label_map = {
                AncMode.ANC: "均衡降噪" if has_light else "降噪",
                AncMode.ANC_LIGHT: "轻度降噪",
                AncMode.TRANSPARENCY: "通透",
                AncMode.OFF: "关闭",
            }
            for mode_val in device.supported_anc_modes:
                btn = QPushButton(label_map.get(mode_val, mode_val.value))
                btn.setObjectName("AncBtn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setProperty("active", "true" if device.anc_mode == mode_val else "false")
                btn.clicked.connect(
                    lambda _checked=False, m=mode_val: self.anc_mode_clicked.emit(self.device.address, m)
                )
                anc_layout.addWidget(btn, 1)

            card_vbox.addWidget(anc_bar)

    def _format_status(self) -> tuple[str, str]:
        has_vendor = bool(self.device.vendor_label and self.device.vendor_label not in ("PnP", "BLE GATT"))
        proto_tag = (
            "BLE"
            if self.device.protocol == DeviceProtocol.BLE
            else ("双模" if self.device.protocol == DeviceProtocol.DUAL else ("音频" if self.device.is_audio else "经典"))
        )
        if self.device.state == ConnectionState.CONNECTED:
            return ("已连接" if has_vendor else f"已连接 · {proto_tag}"), self._palette.success
        if self.device.state == ConnectionState.CONNECTING:
            return "正在快速连接...", self._palette.accent
        if self.device.state == ConnectionState.DISCONNECTING:
            return "正在断开...", self._palette.text_secondary
        return ("已配对" if has_vendor else f"已配对 · {proto_tag}"), self._palette.text_muted

    def _open_menu(self) -> None:
        menu = QMenu(self)
        pin_act = menu.addAction("取消置顶" if self._is_pinned else "置顶到顶部 ★")
        pin_act.triggered.connect(lambda: self.toggle_pin_clicked.emit(self.device.address))

        if self._is_tray_target:
            tray_act = menu.addAction("托盘图标恢复自动选择电量")
            tray_act.triggered.connect(lambda: self.set_tray_target_clicked.emit(""))
        else:
            tray_act = menu.addAction("在托盘图标优先显示此设备电量")
            tray_act.triggered.connect(lambda: self.set_tray_target_clicked.emit(self.device.address))

        menu.addSeparator()
        unpair_act = menu.addAction("删除配对设备")
        unpair_act.triggered.connect(lambda: self.unpair_clicked.emit(self.device.address))

        menu.exec(self.cursor().pos())


class ScanDeviceCard(QFrame):
    """Overflow-safe card for a live-discovered nearby Bluetooth device."""

    pair_clicked = Signal(object)  # DiscoveredDevice

    def __init__(
        self,
        candidate: DiscoveredDevice,
        palette: ThemePalette,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.candidate = candidate
        self.setObjectName("DeviceCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(10)

        root.addWidget(CategoryBadge(candidate.category, palette, connected=False))

        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(2)

        name_lbl = ElidedLabel(candidate.name)
        name_lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        name_lbl.setFixedHeight(20)
        name_lbl.setToolTip(f"{candidate.name}\nMAC: {candidate.formatted_mac}")
        mid.addWidget(name_lbl)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(6)

        proto = "BLE" if candidate.protocol == DeviceProtocol.BLE else ("双模" if candidate.protocol == DeviceProtocol.DUAL else "Classic")
        meta = QLabel(f"{proto} · {candidate.formatted_mac}")
        meta.setStyleSheet(f"color: {palette.text_muted}; font-size: 11px;")
        sub_row.addWidget(meta)

        if candidate.battery_hint is not None and candidate.battery_hint.format_short():
            sub_row.addWidget(BatteryPill(candidate.battery_hint, palette))

        sub_row.addStretch(1)
        mid.addLayout(sub_row)
        root.addLayout(mid, 1)

        root.addWidget(SignalBars(candidate.rssi, palette))

        pair_btn = QPushButton("配对")
        pair_btn.setObjectName("PrimaryPill")
        pair_btn.setCursor(Qt.PointingHandCursor)
        pair_btn.setFixedSize(58, 28)
        pair_btn.clicked.connect(lambda: self.pair_clicked.emit(self.candidate))
        root.addWidget(pair_btn)
