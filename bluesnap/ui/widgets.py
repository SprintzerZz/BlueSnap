"""BlueSnap precision-instrument widgets: uniform 1.5px vector icons, LED signature, tactile TWS telemetry."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, Property, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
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

from bluesnap.i18n import LANG_ZH, tr
from bluesnap.models import (
    AncMode,
    BatteryInfo,
    BluetoothDeviceInfo,
    ConnectionState,
    DeviceCategory,
    DeviceProtocol,
    DiscoveredDevice,
)
from bluesnap.ui.theme import MONO_FONT_STACK, ThemePalette, battery_color

ICON_STROKE = 1.5


def make_check_icon(color: str, size: int = 12) -> QIcon:
    """Create a crisp 2x HiDPI vector checkmark icon for active toggle chips."""
    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.fill(Qt.transparent)
    px.setDevicePixelRatio(float(dpr))
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(size * 0.16, size * 0.54)
    path.lineTo(size * 0.42, size * 0.78)
    path.lineTo(size * 0.86, size * 0.24)
    p.drawPath(path)
    p.end()
    return QIcon(px)


def _draw_charge_bolt(p: QPainter, x: float, y: float, h: float, color: QColor) -> None:
    """Draw a crisp monochrome vector lightning bolt (replaces orange emoji)."""
    w = h * 0.62
    path = QPainterPath()
    path.moveTo(x + w * 0.62, y)
    path.lineTo(x, y + h * 0.56)
    path.lineTo(x + w * 0.45, y + h * 0.56)
    path.lineTo(x + w * 0.32, y + h)
    path.lineTo(x + w, y + h * 0.42)
    path.lineTo(x + w * 0.54, y + h * 0.42)
    path.closeSubpath()
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    p.restore()


class StatusLedDot(QWidget):
    """Signature hardware LED status indicator (solid emerald when live, hollow ring when idle)."""

    def __init__(self, active: bool, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active = active
        self._palette = palette
        self.setFixedSize(8, 8)

    def set_state(self, active: bool, palette: ThemePalette | None = None) -> None:
        self._active = active
        if palette is not None:
            self._palette = palette
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self._palette.success))
            p.drawEllipse(QRectF(1.0, 1.0, 6.0, 6.0))
        else:
            p.setPen(QPen(QColor(self._palette.text_muted), 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(1.5, 1.5, 5.0, 5.0))


class PinMark(QWidget):
    """Subtle monochrome vector pin dot replacing text star glyphs."""

    def __init__(self, palette: ThemePalette, lang: str = LANG_ZH, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self.setFixedSize(12, 12)
        self.setToolTip(tr("tip_pinned", lang))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(self._palette.accent), ICON_STROKE, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.translate(6.0, 6.0)
        p.rotate(45)
        p.drawLine(QPointF(-2.5, -2.5), QPointF(2.5, -2.5))
        p.drawLine(QPointF(0.0, -2.5), QPointF(0.0, 3.5))


class ElidedLabel(QLabel):
    """Single-line QLabel that cleanly elides overflowing text without stretching layouts."""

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
    """Uniform 1.5px-stroke antialiased vector icon button on the 4px grid."""

    def __init__(
        self,
        icon_name: str,
        palette: ThemePalette,
        size: int = 32,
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
        pen = QPen(color, ICON_STROKE, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self._icon_name == "refresh":
            r = 5.5
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 45 * 16, 290 * 16)
            ax = cx + r * math.cos(math.radians(45))
            ay = cy - r * math.sin(math.radians(45))
            p.drawLine(QPointF(ax, ay), QPointF(ax - 3.4, ay - 0.4))
            p.drawLine(QPointF(ax, ay), QPointF(ax + 0.4, ay - 3.4))
        elif self._icon_name == "pin":
            p.translate(cx, cy)
            p.rotate(45)
            p.drawRoundedRect(QRectF(-3.0, -5.5, 6.0, 4.8), 1.2, 1.2)
            p.drawLine(QPointF(-4.2, -0.7), QPointF(4.2, -0.7))
            p.drawLine(QPointF(0.0, -0.7), QPointF(0.0, 5.5))
        elif self._icon_name == "settings":
            p.drawEllipse(QRectF(cx - 2.4, cy - 2.4, 4.8, 4.8))
            p.drawEllipse(QRectF(cx - 5.2, cy - 5.2, 10.4, 10.4))
            for deg in range(0, 360, 60):
                rad = math.radians(deg)
                x1, y1 = cx + 5.1 * math.cos(rad), cy + 5.1 * math.sin(rad)
                x2, y2 = cx + 6.7 * math.cos(rad), cy + 6.7 * math.sin(rad)
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        elif self._icon_name == "more":
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            for dx in (-4.0, 0.0, 4.0):
                p.drawEllipse(QRectF(cx + dx - 1.1, cy - 1.1, 2.2, 2.2))


class CompactSegmentedControl(QFrame):
    """Tactile recessed segmented control (e.g., 系统 | 深色 | 浅色) replacing ugly QComboBox."""

    value_changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        current: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AncStrip")
        self.setFixedHeight(32)
        self._value = current
        self._buttons: dict[str, QPushButton] = {}

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)

        for label, val in options:
            btn = QPushButton(label)
            btn.setObjectName("AncBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(26)
            btn.setMinimumWidth(44)
            btn.setProperty("active", "true" if val == current else "false")
            btn.clicked.connect(lambda _checked=False, v=val: self.set_value(v, emit=True))
            row.addWidget(btn)
            self._buttons[val] = btn

    def set_value(self, val: str, emit: bool = False) -> None:
        if val not in self._buttons:
            return
        changed = val != self._value
        self._value = val
        for k, btn in self._buttons.items():
            btn.setProperty("active", "true" if k == val else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()
        if emit and changed:
            self.value_changed.emit(val)

    def set_labels(self, labels: dict[str, str]) -> None:
        for val, text in labels.items():
            if val in self._buttons:
                self._buttons[val].setText(text)


class NumericStepper(QFrame):
    """Tactile hardware stepper (− 20% +) with tabular monospace readout."""

    value_changed = Signal(int)

    def __init__(
        self,
        value: int,
        minimum: int = 10,
        maximum: int = 50,
        step: int = 5,
        suffix: str = "%",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StepperBox")
        self.setFixedSize(108, 32)
        self._value = value
        self._min = minimum
        self._max = maximum
        self._step = step
        self._suffix = suffix

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)

        self._minus = QPushButton("−")
        self._minus.setObjectName("StepperBtn")
        self._minus.setCursor(Qt.PointingHandCursor)
        self._minus.setFixedSize(26, 26)
        self._minus.clicked.connect(lambda: self._nudge(-self._step))
        row.addWidget(self._minus)

        self._lbl = QLabel(f"{value}{suffix}")
        self._lbl.setObjectName("StepperValue")
        self._lbl.setAlignment(Qt.AlignCenter)
        row.addWidget(self._lbl, 1)

        self._plus = QPushButton("+")
        self._plus.setObjectName("StepperBtn")
        self._plus.setCursor(Qt.PointingHandCursor)
        self._plus.setFixedSize(26, 26)
        self._plus.clicked.connect(lambda: self._nudge(self._step))
        row.addWidget(self._plus)

        self._sync_buttons()

    def _nudge(self, delta: int) -> None:
        new_val = max(self._min, min(self._max, self._value + delta))
        if new_val != self._value:
            self._value = new_val
            self._lbl.setText(f"{self._value}{self._suffix}")
            self._sync_buttons()
            self.value_changed.emit(self._value)

    def _sync_buttons(self) -> None:
        self._minus.setEnabled(self._value > self._min)
        self._plus.setEnabled(self._value < self._max)


class ToggleSwitch(QWidget):
    """Tactile single-curve hardware toggle switch (accent only when ON)."""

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
            p.setPen(QPen(QColor(self._palette.text_muted), 1.1))
            p.setBrush(QColor(self._palette.surface_recessed))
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
    """Quiet graphite 8px-radius hardware tile with unified 1.5px stroke icon."""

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

        bg = QColor(self._palette.raised_bg if self._connected else self._palette.surface_recessed)
        fg = QColor(self._palette.text_primary if self._connected else self._palette.text_muted)

        p.setPen(QPen(QColor(237, 237, 237, 22 if self._palette.dark else 18), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0.5, 0.5, 35.0, 35.0), 8.0, 8.0)

        pen = QPen(fg, ICON_STROKE, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cat = self._category
        if cat == DeviceCategory.HEADPHONES:
            p.drawArc(QRectF(10.5, 10.5, 15.0, 15.0), 0, 180 * 16)
            p.setBrush(fg)
            p.drawRoundedRect(QRectF(9.5, 17.5, 3.6, 7.5), 1.6, 1.6)
            p.drawRoundedRect(QRectF(22.9, 17.5, 3.6, 7.5), 1.6, 1.6)
        elif cat == DeviceCategory.EARBUDS:
            p.drawEllipse(QRectF(10.5, 12.0, 5.5, 5.5))
            p.drawLine(QPointF(13.2, 17.5), QPointF(13.2, 24.5))
            p.drawEllipse(QRectF(20.0, 12.0, 5.5, 5.5))
            p.drawLine(QPointF(22.8, 17.5), QPointF(22.8, 24.5))
        elif cat == DeviceCategory.SPEAKER:
            p.drawRoundedRect(QRectF(11.5, 8.5, 13.0, 19.0), 2.5, 2.5)
            p.drawEllipse(QRectF(15.2, 18.2, 5.6, 5.6))
            p.drawEllipse(QRectF(16.6, 11.8, 2.8, 2.8))
        elif cat == DeviceCategory.MOUSE:
            p.drawRoundedRect(QRectF(12.5, 9.5, 11.0, 17.0), 5.5, 5.5)
            p.drawLine(QPointF(18.0, 12.5), QPointF(18.0, 16.0))
        elif cat == DeviceCategory.KEYBOARD:
            p.drawRoundedRect(QRectF(8.5, 12.5, 19.0, 11.0), 2.0, 2.0)
            for x in (11.5, 15.5, 19.5, 23.5):
                p.drawPoint(QPointF(x, 16.0))
            p.drawLine(QPointF(13.5, 20.0), QPointF(22.5, 20.0))
        elif cat == DeviceCategory.CONTROLLER:
            p.drawRoundedRect(QRectF(9.5, 13.5, 17.0, 9.5), 4.0, 4.0)
            p.drawLine(QPointF(13.0, 18.2), QPointF(16.0, 18.2))
            p.drawLine(QPointF(14.5, 16.7), QPointF(14.5, 19.7))
            p.drawPoint(QPointF(21.5, 17.2))
            p.drawPoint(QPointF(23.5, 19.2))
        elif cat == DeviceCategory.PHONE:
            p.drawRoundedRect(QRectF(12.5, 8.5, 11.0, 19.0), 2.0, 2.0)
            p.drawLine(QPointF(16.0, 24.5), QPointF(20.0, 24.5))
        elif cat == DeviceCategory.WATCH:
            p.drawRoundedRect(QRectF(13.0, 12.0, 10.0, 12.0), 2.5, 2.5)
            p.drawLine(QPointF(15.0, 9.0), QPointF(21.0, 9.0))
            p.drawLine(QPointF(15.0, 27.0), QPointF(21.0, 27.0))
        else:
            path = QPainterPath()
            path.moveTo(14.5, 13.0)
            path.lineTo(21.5, 20.5)
            path.lineTo(18.0, 24.5)
            path.lineTo(18.0, 11.5)
            path.lineTo(21.5, 15.5)
            path.lineTo(14.5, 23.0)
            p.drawPath(path)


class SingleBatteryMeter(QWidget):
    """Inline precision micro-meter + tabular monospace readout for single-battery devices."""

    def __init__(
        self,
        battery: BatteryInfo,
        palette: ThemePalette,
        lang: str = LANG_ZH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._level = battery.primary_level
        self._charging = battery.is_charging
        self._palette = palette
        self._text = f"{self._level}%" if self._level is not None else ""
        self._bar_color = QColor(battery_color(self._level, palette))

        tip = tr("battery_tip", lang, text=self._text)
        src = battery.protocol_label or battery.source.value
        if src:
            tip += f" · {src}"
        if self._charging:
            tip += f" · {tr('charging', lang)}"
        self.setToolTip(tip)

        self._font = QFont("Cascadia Mono", 9)
        self._font.setStyleHint(QFont.Monospace)
        self._font.setWeight(QFont.Medium)
        self.setFont(self._font)
        text_w = self.fontMetrics().horizontalAdvance(self._text)
        bolt_w = 10 if self._charging else 0
        self.setFixedSize(16 + 5 + text_w + bolt_w + 2, 16)

    def paintEvent(self, _event) -> None:
        if self._level is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        # Precision 16x4 recessed track + level fill
        track_rect = QRectF(0.0, 6.0, 16.0, 4.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(237, 237, 237, 24) if self._palette.dark else QColor(23, 23, 23, 22))
        p.drawRoundedRect(track_rect, 2.0, 2.0)

        if self._level > 0:
            fill_w = max(3.0, 16.0 * (self._level / 100.0))
            p.setBrush(self._bar_color)
            p.drawRoundedRect(QRectF(0.0, 6.0, fill_w, 4.0), 2.0, 2.0)

        # Tabular monospace figure
        p.setFont(self._font)
        text_color = self._bar_color if self._level <= 20 else QColor(self._palette.text_secondary)
        p.setPen(text_color)
        tx = 21.0
        p.drawText(QRectF(tx, 0.0, self.width() - tx, 16.0), Qt.AlignVCenter | Qt.AlignLeft, self._text)

        if self._charging:
            tw = self.fontMetrics().horizontalAdvance(self._text)
            _draw_charge_bolt(p, tx + tw + 3.0, 3.0, 10.0, QColor(self._palette.success))


class _TwsCell(QWidget):
    """Single instrument cell (L / R / Case) inside TwsBatteryDeck."""

    def __init__(
        self,
        label: str,
        level: int,
        charging: bool,
        palette: ThemePalette,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._label = label
        self._level = max(0, min(100, int(level)))
        self._charging = charging
        self._palette = palette
        self._bar_color = QColor(battery_color(self._level, palette))
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        mono = QFont("Cascadia Mono", 9)
        mono.setStyleHint(QFont.Monospace)
        mono.setWeight(QFont.Medium)

        # Top-left channel label ("L", "R", "盒" / "Case")
        lbl_font = QFont(self.font())
        lbl_font.setPointSize(9)
        lbl_font.setWeight(QFont.Medium)
        p.setFont(lbl_font)
        p.setPen(QColor(self._palette.text_muted))
        p.drawText(QRectF(0.0, 0.0, 38.0, 18.0), Qt.AlignVCenter | Qt.AlignLeft, self._label)

        # Top-right tabular percentage + monochrome bolt
        val_text = f"{self._level}%"
        p.setFont(mono)
        val_color = self._bar_color if self._level <= 20 else QColor(self._palette.text_primary)
        p.setPen(val_color)
        val_w = p.fontMetrics().horizontalAdvance(val_text)
        bolt_gap = 10.0 if self._charging else 0.0
        p.drawText(QRectF(0.0, 0.0, w - bolt_gap, 18.0), Qt.AlignVCenter | Qt.AlignRight, val_text)

        if self._charging:
            _draw_charge_bolt(p, w - 7.5, 4.0, 10.0, QColor(self._palette.success))

        # Bottom precision 3px meter bar
        bar_y = 24.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(237, 237, 237, 24) if self._palette.dark else QColor(23, 23, 23, 22))
        p.drawRoundedRect(QRectF(0.0, bar_y, w, 3.0), 1.5, 1.5)

        if self._level > 0:
            fill_w = max(4.0, w * (self._level / 100.0))
            p.setBrush(self._bar_color)
            p.drawRoundedRect(QRectF(0.0, bar_y, fill_w, 3.0), 1.5, 1.5)


class TwsBatteryDeck(QFrame):
    """Crafted Moment #1: Hardware-grade L / R / Case precision battery telemetry deck."""

    def __init__(
        self,
        battery: BatteryInfo,
        palette: ThemePalette,
        lang: str = LANG_ZH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("BatteryDeck")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        parts: list[tuple[str, int, bool]] = []
        if battery.left is not None:
            parts.append(("L", battery.left, battery.left_charging))
        if battery.right is not None:
            parts.append(("R", battery.right, battery.right_charging))
        if battery.case is not None:
            parts.append((tr("case_short", lang), battery.case, battery.case_charging))

        chg_word = tr("charging", lang)
        tip_parts = [f"{lbl} {lvl}%{(' ' + chg_word) if chg else ''}" for lbl, lvl, chg in parts]
        src = battery.protocol_label or battery.source.value
        self.setToolTip(" · ".join(tip_parts) + (f" ({src})" if src else ""))

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(12)

        for idx, (lbl, lvl, chg) in enumerate(parts):
            if idx > 0:
                div = QFrame()
                div.setFixedWidth(1)
                div.setFixedHeight(24)
                div.setStyleSheet(f"background-color: {palette.border}; border: none;")
                row.addWidget(div)
            row.addWidget(_TwsCell(lbl, lvl, chg, palette), 1)


class SignalBars(QWidget):
    """4-bar RSSI strength indicator + exact mono dBm tooltip."""

    def __init__(
        self,
        rssi: int | None,
        palette: ThemePalette,
        lang: str = LANG_ZH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._rssi = rssi
        self._palette = palette
        self.setFixedSize(20, 16)
        self.setToolTip(f"{rssi} dBm" if rssi is not None else tr("signal_unknown", lang))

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
        inactive_col = QColor(237, 237, 237, 36) if self._palette.dark else QColor(23, 23, 23, 30)
        for i, h in enumerate(heights):
            color = QColor(self._palette.accent) if i < active else inactive_col
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(i * 5, 14 - h, 3.0, h), 1.5, 1.5)


class PairedDeviceCard(QFrame):
    """Quiet graphite device card with LED signature, tactile battery telemetry & ANC rocker."""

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
        lang: str = LANG_ZH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.device = device
        self._is_pinned = is_pinned
        self._is_tray_target = is_tray_target
        self._palette = palette
        self._lang = lang

        self.setObjectName("DeviceCard")
        self.setProperty("connected", "true" if device.is_connected else "false")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

        card_vbox = QVBoxLayout(self)
        card_vbox.setContentsMargins(16, 12, 16, 12)
        card_vbox.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(12)

        # Column 1: Uniform 36x36 neutral tile icon
        top_row.addWidget(CategoryBadge(device.category, palette, connected=device.is_connected), 0, Qt.AlignVCenter)

        # Column 2: Name + LED signature + quiet mono meta
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(4)

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(6)

        name_lbl = ElidedLabel(device.name)
        name_lbl.setStyleSheet(
            f"font-weight: 500; font-size: 13.5px; color: {palette.text_primary};"
        )
        name_lbl.setFixedHeight(20)
        name_lbl.setToolTip(f"{device.name}\n{device.formatted_mac}")
        name_row.addWidget(name_lbl, 1)

        if is_pinned:
            name_row.addWidget(PinMark(palette, lang), 0, Qt.AlignVCenter)

        mid.addLayout(name_row)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(4)

        meta_row.addWidget(StatusLedDot(device.is_connected, palette), 0, Qt.AlignVCenter)

        status_text, status_color = self._format_status()
        status_lbl = QLabel(status_text)
        status_lbl.setStyleSheet(f"color: {status_color}; font-size: 12px; font-weight: 400;")
        meta_row.addWidget(status_lbl)

        proto_text = self._protocol_meta()
        if proto_text:
            sep = QLabel("·")
            sep.setStyleSheet(f"color: {palette.text_muted}; font-size: 11px;")
            meta_row.addWidget(sep)
            proto_lbl = QLabel(proto_text)
            proto_lbl.setObjectName("MonoMeta")
            meta_row.addWidget(proto_lbl)

        show_tws_deck = bool(device.is_connected and device.battery and device.battery.has_tws_detail)
        if device.battery is not None and device.battery.primary_level is not None and not show_tws_deck:
            sep2 = QLabel("·")
            sep2.setStyleSheet(f"color: {palette.text_muted}; font-size: 11px;")
            meta_row.addWidget(sep2)
            meta_row.addWidget(SingleBatteryMeter(device.battery, palette, lang), 0, Qt.AlignVCenter)

        meta_row.addStretch(1)
        mid.addLayout(meta_row)

        top_row.addLayout(mid, 1)

        # Column 3: Quiet more button + crisp 32px action button
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)

        more_btn = VectorIconButton("more", palette, size=32)
        more_btn.setToolTip(tr("tip_more", lang))
        more_btn.clicked.connect(self._open_menu)
        actions.addWidget(more_btn)

        busy = device.state in (ConnectionState.CONNECTING, ConnectionState.DISCONNECTING)
        if device.state == ConnectionState.CONNECTING:
            btn_text = tr("btn_connecting", lang)
        elif device.state == ConnectionState.DISCONNECTING:
            btn_text = tr("btn_disconnecting", lang)
        elif device.is_connected:
            btn_text = tr("btn_disconnect", lang)
        else:
            btn_text = tr("btn_connect", lang)

        act_btn = QPushButton(btn_text)
        act_btn.setObjectName("SecondaryPill" if device.is_connected else "PrimaryPill")
        act_btn.setCursor(Qt.PointingHandCursor)
        act_btn.setEnabled(not busy)
        act_btn.setFixedSize(84 if lang == "en" else 64, 32)
        act_btn.clicked.connect(lambda: self.toggle_connect_clicked.emit(self.device.address))
        actions.addWidget(act_btn)

        top_row.addLayout(actions)
        card_vbox.addLayout(top_row)

        # Moment #1: Tactile TWS Battery Deck (full instrument deck on connected TWS devices)
        if show_tws_deck and device.battery is not None:
            card_vbox.addWidget(TwsBatteryDeck(device.battery, palette, lang))

        # Moment #2: Recessed Hardware ANC Rocker (only for connected ANC-capable devices)
        if device.is_connected and device.supports_anc and device.supported_anc_modes:
            anc_bar = QFrame()
            anc_bar.setObjectName("AncStrip")
            anc_bar.setFixedHeight(36)
            anc_layout = QHBoxLayout(anc_bar)
            anc_layout.setContentsMargins(2, 2, 2, 2)
            anc_layout.setSpacing(2)

            has_light = AncMode.ANC_LIGHT in device.supported_anc_modes
            label_map = {
                AncMode.ANC: tr("anc_balanced", lang) if has_light else tr("anc_on", lang),
                AncMode.ANC_LIGHT: tr("anc_light", lang),
                AncMode.TRANSPARENCY: tr("anc_aware", lang),
                AncMode.OFF: tr("anc_off", lang),
            }
            for mode_val in device.supported_anc_modes:
                btn = QPushButton(label_map.get(mode_val, mode_val.value))
                btn.setObjectName("AncBtn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFixedHeight(30)
                btn.setProperty("active", "true" if device.anc_mode == mode_val else "false")
                btn.clicked.connect(
                    lambda _checked=False, m=mode_val: self.anc_mode_clicked.emit(self.device.address, m)
                )
                anc_layout.addWidget(btn, 1)

            card_vbox.addWidget(anc_bar)

    def _protocol_meta(self) -> str:
        if self.device.vendor_label and self.device.vendor_label not in ("PnP", "BLE GATT"):
            return self.device.vendor_label
        if self.device.protocol == DeviceProtocol.BLE:
            return "BLE"
        if self.device.protocol == DeviceProtocol.DUAL:
            return "Dual"
        return ""

    def _format_status(self) -> tuple[str, str]:
        if self.device.state == ConnectionState.CONNECTED:
            return tr("status_connected", self._lang), self._palette.text_secondary
        if self.device.state == ConnectionState.CONNECTING:
            return tr("status_connecting", self._lang), self._palette.accent
        if self.device.state == ConnectionState.DISCONNECTING:
            return tr("status_disconnecting", self._lang), self._palette.text_secondary
        return tr("status_disconnected", self._lang), self._palette.text_muted

    def _open_menu(self) -> None:
        menu = QMenu(self)
        pin_act = menu.addAction(tr("menu_unpin" if self._is_pinned else "menu_pin", self._lang))
        pin_act.triggered.connect(lambda: self.toggle_pin_clicked.emit(self.device.address))

        if self._is_tray_target:
            tray_act = menu.addAction(tr("menu_tray_auto", self._lang))
            tray_act.triggered.connect(lambda: self.set_tray_target_clicked.emit(""))
        else:
            tray_act = menu.addAction(tr("menu_tray_pin", self._lang))
            tray_act.triggered.connect(lambda: self.set_tray_target_clicked.emit(self.device.address))

        menu.addSeparator()
        unpair_act = menu.addAction(tr("menu_unpair", self._lang))
        unpair_act.triggered.connect(lambda: self.unpair_clicked.emit(self.device.address))

        menu.exec(self.cursor().pos())


class ScanDeviceCard(QFrame):
    """Quiet graphite card for a live-discovered nearby Bluetooth device."""

    pair_clicked = Signal(object)  # DiscoveredDevice

    def __init__(
        self,
        candidate: DiscoveredDevice,
        palette: ThemePalette,
        lang: str = LANG_ZH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.candidate = candidate
        self.setObjectName("DeviceCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(12)

        root.addWidget(CategoryBadge(candidate.category, palette, connected=False))

        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(4)

        name_lbl = ElidedLabel(candidate.name)
        name_lbl.setStyleSheet(f"font-weight: 500; font-size: 13.5px; color: {palette.text_primary};")
        name_lbl.setFixedHeight(20)
        name_lbl.setToolTip(f"{candidate.name}\n{candidate.formatted_mac}")
        mid.addWidget(name_lbl)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(8)

        proto = "BLE" if candidate.protocol == DeviceProtocol.BLE else ("Dual" if candidate.protocol == DeviceProtocol.DUAL else "Classic")
        rssi_str = f" · {candidate.rssi} dBm" if candidate.rssi is not None else ""
        short_mac = candidate.formatted_mac[-5:] if len(candidate.formatted_mac) >= 5 else candidate.formatted_mac
        if candidate.rssi is not None:
            meta_text = f"{proto} · {candidate.rssi} dBm · {short_mac}"
        else:
            meta_text = f"{proto} · {candidate.formatted_mac}"
        full_tip = f"{candidate.name}\n{proto} · {candidate.formatted_mac}{rssi_str}"
        name_lbl.setToolTip(full_tip)

        meta = ElidedLabel(meta_text)
        meta.setObjectName("MonoMeta")
        meta.setFixedHeight(16)
        meta.setToolTip(full_tip)
        sub_row.addWidget(meta, 1)
        mid.addLayout(sub_row)
        root.addLayout(mid, 1)

        root.addWidget(SignalBars(candidate.rssi, palette, lang), 0, Qt.AlignVCenter)

        pair_btn = QPushButton(tr("btn_pair", lang))
        pair_btn.setObjectName("PrimaryPill")
        pair_btn.setCursor(Qt.PointingHandCursor)
        pair_btn.setFixedSize(64 if lang == "en" else 56, 32)
        pair_btn.clicked.connect(lambda: self.pair_clicked.emit(self.candidate))
        root.addWidget(pair_btn)
