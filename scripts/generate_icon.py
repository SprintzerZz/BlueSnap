"""Generate multi-resolution Windows .ico icon for BlueSnap (Graphite Precision style)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap

SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_icon_pixmap(size: int) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    s = float(size)
    margin = s * 0.06
    box = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
    radius = s * 0.24

    # Matte graphite rounded squircle backdrop with subtle hairline rim
    p.setPen(QPen(QColor("#323238"), max(1.0, s * 0.025)))
    p.setBrush(QColor("#17171A"))
    p.drawRoundedRect(box, radius, radius)

    # Subtle top-right live telemetry arc (sky cobalt accent, restrained)
    arc_margin = s * 0.16
    arc_rect = QRectF(arc_margin, arc_margin, s - 2 * arc_margin, s - 2 * arc_margin)
    p.setPen(QPen(QColor(237, 237, 237, 26), max(1.2, s * 0.045), Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(arc_rect)

    p.setPen(QPen(QColor("#38BDF8"), max(1.3, s * 0.05), Qt.SolidLine, Qt.RoundCap))
    # 78% telemetry arc starting at 12 o'clock clockwise
    p.drawArc(arc_rect, 90 * 16, -int(round(0.78 * 360 * 16)))

    # Crisp off-white Bluetooth rune centered inside the ring
    cx = s * 0.50
    cy = s * 0.50
    rx = s * 0.145
    ry = s * 0.22

    rune = QPainterPath()
    rune.moveTo(QPointF(cx - rx * 0.92, cy - ry * 0.44))
    rune.lineTo(QPointF(cx + rx, cy + ry * 0.46))
    rune.lineTo(QPointF(cx, cy + ry))
    rune.lineTo(QPointF(cx, cy - ry))
    rune.lineTo(QPointF(cx + rx, cy - ry * 0.46))
    rune.lineTo(QPointF(cx - rx * 0.92, cy + ry * 0.44))

    p.setPen(QPen(QColor("#EDEDED"), max(1.4, s * 0.058), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(rune)

    p.end()
    return pix


def pixmap_to_png_bytes(pix: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    pix.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return data


def write_ico(path: Path, png_frames: list[tuple[int, bytes]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = len(png_frames)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries: list[bytes] = []
    blobs: list[bytes] = []
    for size, png in png_frames:
        dim = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset))
        blobs.append(png)
        offset += len(png)
    path.write_bytes(header + b"".join(entries) + b"".join(blobs))


def main() -> None:
    _app = QGuiApplication(sys.argv)
    repo_root = Path(__file__).resolve().parent.parent
    ico_path = repo_root / "assets" / "bluesnap.ico"
    frames: list[tuple[int, bytes]] = []
    for sz in SIZES:
        pix = render_icon_pixmap(sz)
        frames.append((sz, pixmap_to_png_bytes(pix)))
        if sz == 256 and len(sys.argv) > 1:
            preview_path = Path(sys.argv[1])
            preview_path.parent.mkdir(parents=True, exist_ok=True)
            pix.save(str(preview_path), "PNG")
    write_ico(ico_path, frames)
    print(f"Generated {ico_path} ({ico_path.stat().st_size} bytes, sizes={SIZES})")


if __name__ == "__main__":
    main()
