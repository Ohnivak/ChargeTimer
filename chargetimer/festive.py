"""Vector decorations for the Festive theme (Christmas). Drawn with QPainter so they look the same on every OS.
Kept to the window's edges (top string of lights, bottom snow with a snowman and gingerbread cookies) so the timers stay the focus."""
import math
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath, QBrush

BULBS = ("#ff4d4d", "#ffd23f", "#3ddc84", "#4da3ff", "#ff8a3d")
LIGHTS_H = 40  # vertical space reserved at the top for the string of lights


def _bulb(p, x, y, color, lit):
    c = QColor(color)
    if lit:
        glow = QColor(c); glow.setAlpha(60); p.setPen(Qt.NoPen); p.setBrush(glow); p.drawEllipse(QPointF(x, y + 7), 11, 11)
    else:
        c = c.darker(220)
    p.setPen(Qt.NoPen); p.setBrush(QColor("#2b2b2b")); p.drawRoundedRect(QRectF(x - 2.5, y - 3, 5, 5), 1, 1)  # socket
    p.setBrush(c); p.drawEllipse(QPointF(x, y + 7), 4.2, 6)


def draw_lights(p, w, phase):
    """Two gentle swags of wire across the top with bulbs that twinkle (phase flips which half is lit)."""
    p.setRenderHint(QPainter.Antialiasing)
    n = max(2, int(w // 330)); seg = w / n; i = 0
    for k in range(n):
        x0, x1 = k * seg, (k + 1) * seg; path = QPainterPath(QPointF(x0, 2)); path.quadTo(QPointF((x0 + x1) / 2, 30), QPointF(x1, 2))
        p.setPen(QPen(QColor("#1d3d2b").lighter(130), 2)); p.setBrush(Qt.NoBrush); p.drawPath(path)
        m = int(seg // 34)
        for j in range(1, m):
            t = j / m; pt = path.pointAtPercent(t)
            _bulb(p, pt.x(), pt.y() - 1, BULBS[i % len(BULBS)], (i + phase) % 2 == 0); i += 1


def draw_snow_ground(p, w, h):
    p.setRenderHint(QPainter.Antialiasing); path = QPainterPath(QPointF(0, h))
    path.lineTo(0, h - 12)
    x = 0.0
    while x < w:
        path.quadTo(QPointF(x + 45, h - 22), QPointF(x + 90, h - 12)); x += 90
    path.lineTo(w, h); path.closeSubpath()
    p.setPen(Qt.NoPen); p.setBrush(QColor("#f4f8fb")); p.drawPath(path)


def draw_snowman(p, x, y, s=1.0):
    """x = center, y = ground level."""
    p.save(); p.translate(x, y); p.scale(s, s); p.setRenderHint(QPainter.Antialiasing)
    out = QPen(QColor("#b9c7d3"), 1.5); white = QColor("#ffffff")
    p.setPen(out); p.setBrush(white)
    p.drawEllipse(QPointF(0, -14), 15, 15); p.drawEllipse(QPointF(0, -37), 11.5, 11.5); p.drawEllipse(QPointF(0, -56), 9, 9)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#222")); p.drawRect(QRectF(-8, -73, 16, 11)); p.drawRect(QRectF(-12, -64.5, 24, 3))  # hat
    p.setBrush(QColor("#c62828")); p.drawRect(QRectF(-8, -64.5, 16, 2.5))  # hat band
    p.drawRoundedRect(QRectF(-11, -48, 22, 5), 2.5, 2.5); p.drawRect(QRectF(5, -45, 5, 13))  # scarf
    p.setBrush(QColor("#222")); p.drawEllipse(QPointF(-3.3, -57.5), 1.3, 1.3); p.drawEllipse(QPointF(3.3, -57.5), 1.3, 1.3)
    for yy in (-40, -33, -14, -7): p.drawEllipse(QPointF(0, yy), 1.5, 1.5)
    nose = QPainterPath(QPointF(0, -55)); nose.lineTo(10, -53); nose.lineTo(0, -52); p.setBrush(QColor("#ff8a1f")); p.drawPath(nose)
    p.setPen(QPen(QColor("#6b4423"), 2, Qt.SolidLine, Qt.RoundCap)); p.drawLine(-10, -38, -22, -48); p.drawLine(10, -38, 22, -48)  # arms
    p.restore()


def draw_gingerbread(p, x, y, s=1.0):
    """x = center, y = ground level."""
    p.save(); p.translate(x, y); p.scale(s, s); p.setRenderHint(QPainter.Antialiasing)
    brown = QColor("#b9753a")
    pen = QPen(brown, 9, Qt.SolidLine, Qt.RoundCap); p.setPen(pen)
    p.drawLine(-5, -9, -9, -3); p.drawLine(5, -9, 9, -3)         # legs
    p.drawLine(-7, -26, -15, -34); p.drawLine(7, -26, 15, -34)    # arms
    p.setPen(Qt.NoPen); p.setBrush(brown); p.drawRoundedRect(QRectF(-9, -33, 18, 26), 8, 8); p.drawEllipse(QPointF(0, -41), 8.5, 8.5)
    p.setPen(QPen(QColor("#fffaf0"), 2, Qt.SolidLine, Qt.RoundCap))  # icing cuffs
    p.drawLine(-17, -36, -13, -32); p.drawLine(17, -36, 13, -32); p.drawLine(-11, -4, -7, -1); p.drawLine(11, -4, 7, -1)
    p.setPen(Qt.NoPen); p.setBrush(QColor("#3b2314")); p.drawEllipse(QPointF(-3, -43), 1.2, 1.2); p.drawEllipse(QPointF(3, -43), 1.2, 1.2)
    p.setBrush(QColor("#c62828")); p.drawEllipse(QPointF(0, -26), 2, 2); p.drawEllipse(QPointF(0, -19), 2, 2)
    p.setPen(QPen(QColor("#fffaf0"), 1.5, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush)
    sm = QPainterPath(QPointF(-3.5, -38.5)); sm.quadTo(QPointF(0, -35), QPointF(3.5, -38.5)); p.drawPath(sm)
    p.restore()


def draw_candy_cane(p, x, y, s=1.0):
    p.save(); p.translate(x, y); p.scale(s, s); p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath(QPointF(0, 0)); path.lineTo(0, -34); path.arcTo(QRectF(0, -46, 14, 24), 180, -180)
    for col, wd, dash in (("#ffffff", 6, None), ("#d32f2f", 6, (1.2, 1.8))):
        pen = QPen(QColor(col), wd, Qt.SolidLine, Qt.FlatCap)
        if dash: pen.setDashPattern(list(dash))
        p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawPath(path)
    p.restore()


def draw_scene(p, w, h):
    """Snow drift along the bottom with a small group on the right, clear of the Stop button and the cards."""
    draw_snow_ground(p, w, h); g = h - 12
    draw_candy_cane(p, w - 40, g + 2, 1.1)
    draw_gingerbread(p, w - 90, g + 2, 1.2)
    draw_snowman(p, w - 156, g + 4, 1.2)
    draw_gingerbread(p, w - 226, g + 2, 1.0)
