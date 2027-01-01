"""Programmatic app icon for ADIF Hub.

Drawn with QPainter so no external image files or dependencies are needed.
Call ``make_icon(size)`` to get a QIcon at any resolution.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PyQt6.QtGui import QIcon


def make_icon(size: int = 256) -> "QIcon":
    """Return a QIcon drawn at *size* × *size* pixels."""
    from PyQt6.QtCore import Qt, QPointF, QRectF
    from PyQt6.QtGui import (
        QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap,
        QRadialGradient,
    )

    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = float(size)

    # ── Background rounded square ───────────────────────────────────────
    r_corner = s * 0.20
    bg = QRectF(0, 0, s, s)

    p.setBrush(QBrush(QColor("#0d1d3a")))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(bg, r_corner, r_corner)

    # Radial highlight (lighter centre, darker edges)
    grad = QRadialGradient(s * 0.50, s * 0.38, s * 0.58)
    grad.setColorAt(0.0, QColor(35, 65, 130, 200))
    grad.setColorAt(1.0, QColor(4,  10,  25, 200))
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(bg, r_corner, r_corner)

    # Clip everything to the rounded rect from here on
    clip = QPainterPath()
    clip.addRoundedRect(bg, r_corner, r_corner)
    p.setClipPath(clip)

    # ── Antenna geometry ────────────────────────────────────────────────
    tip   = QPointF(s * 0.500, s * 0.395)   # top of antenna mast
    base  = QPointF(s * 0.500, s * 0.785)   # bottom of mast

    # ── Signal arcs (upper semicircles centred on tip) ──────────────────
    arc_data = [
        # (radius_fraction, colour,   width_fraction, opacity)
        (0.109, "#00eeff", 0.047, 1.00),   # innermost – bright cyan
        (0.219, "#00ccdd", 0.033, 0.82),   # middle
        (0.328, "#0099bb", 0.023, 0.55),   # outer – fainter
    ]

    for r_frac, hex_col, w_frac, alpha in arc_data:
        r   = s * r_frac
        col = QColor(hex_col)
        col.setAlphaF(alpha)
        pen = QPen(col, s * w_frac)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Qt angles: 0° = 3 o'clock, positive = counter-clockwise.
        # 0..180° draws the upper semicircle.
        p.drawArc(
            QRectF(tip.x() - r, tip.y() - r, r * 2.0, r * 2.0),
            0 * 16,
            180 * 16,
        )

    # ── Mast ────────────────────────────────────────────────────────────
    pen_mast = QPen(QColor("white"), s * 0.047)
    pen_mast.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_mast)
    p.drawLine(tip, base)

    # ── Crossbar ────────────────────────────────────────────────────────
    cross_y  = tip.y() + (base.y() - tip.y()) * 0.42
    cross_hw = s * 0.109   # half-width
    pen_cross = QPen(QColor("white"), s * 0.039)
    pen_cross.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_cross)
    p.drawLine(QPointF(tip.x() - cross_hw, cross_y),
               QPointF(tip.x() + cross_hw, cross_y))

    # ── Ground plane ────────────────────────────────────────────────────
    gnd_y  = base.y()
    gnd_hw = s * 0.172

    pen_gnd = QPen(QColor("#8eadd4"), s * 0.035)
    pen_gnd.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_gnd)
    p.drawLine(QPointF(tip.x() - gnd_hw, gnd_y),
               QPointF(tip.x() + gnd_hw, gnd_y))

    # Second thinner ground line
    pen_gnd2 = QPen(QColor("#5a7aa4"), s * 0.023)
    pen_gnd2.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_gnd2)
    p.drawLine(QPointF(tip.x() - gnd_hw * 0.68, gnd_y + s * 0.040),
               QPointF(tip.x() + gnd_hw * 0.68, gnd_y + s * 0.040))

    # ── Hub nodes at the base (represent multiple inputs/outputs) ────────
    node_y  = base.y() + s * 0.100
    node_r  = s * 0.040
    nodes = [
        (tip.x() - s * 0.195, node_y, "#00eeff"),   # left  – cyan
        (tip.x(),              node_y, "#44ffaa"),   # centre – green
        (tip.x() + s * 0.195, node_y, "#ff8844"),   # right  – orange
    ]
    # Connection lines from base to nodes
    for nx, ny, _ in nodes:
        pen_line = QPen(QColor("#3366aa"), s * 0.016)
        pen_line.setStyle(Qt.PenStyle.DotLine)
        p.setPen(pen_line)
        p.drawLine(base, QPointF(nx, ny))

    # Node circles
    p.setPen(Qt.PenStyle.NoPen)
    for nx, ny, hex_col in nodes:
        # Subtle glow
        glow = QRadialGradient(nx, ny, node_r * 2.2)
        gc = QColor(hex_col)
        gc.setAlphaF(0.35)
        glow.setColorAt(0.0, gc)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(nx, ny), node_r * 2.2, node_r * 2.2)
        # Solid dot
        p.setBrush(QBrush(QColor(hex_col)))
        p.drawEllipse(QPointF(nx, ny), node_r, node_r)

    # ── Antenna tip dot ─────────────────────────────────────────────────
    p.setBrush(QBrush(QColor("#00eeff")))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(tip, s * 0.027, s * 0.027)

    p.end()
    return QIcon(pix)
