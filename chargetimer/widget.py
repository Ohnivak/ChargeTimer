"""Compact widget: the active charge code on one wide row, every other charge code in two columns beneath.
Charge codes only; tasks are never shown. Click a code to switch to it, click the stop square to stop."""
from PySide6.QtCore import Qt, QTimer, QDate
from PySide6.QtGui import QColor, QFont, QPainter, QFontMetrics
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QToolButton, QScrollArea,
                               QFrame, QSizePolicy)
from . import ui


class ElideLabel(QLabel):
    """Single-line label that shortens with an ellipsis instead of widening the widget."""
    def __init__(self, text="", parent=None):
        super().__init__(parent); self._full = text; self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); self.setText(text)

    def setText(self, t):
        self._full = t; self._fit()

    def resizeEvent(self, e): super().resizeEvent(e); self._fit()

    def _fit(self):
        super().setText(QFontMetrics(self.font()).elidedText(self._full, Qt.ElideRight, max(self.width(), 20)))


def _font(label, pt, bold=False):
    f = QFont(label.font()); f.setPointSize(pt); f.setBold(bold); label.setFont(f)


class ActiveRow(QWidget):
    """Wide top row. Running: green with big name and time plus a stop square. Idle: shows today's total."""
    def __init__(self, win):
        super().__init__(); self.win, self.running = win, False
        v = QVBoxLayout(self); v.setContentsMargins(16, 10, 14, 12); v.setSpacing(0)
        self.stop = QToolButton(); self.stop.setText("■"); self.stop.setFixedSize(46, 46); self.stop.setCursor(Qt.PointingHandCursor)
        self.stop.setToolTip("Stop"); self.stop.clicked.connect(win.stop)
        self.stop.setStyleSheet("QToolButton{background:#d33;color:white;border:none;border-radius:23px;font-size:18px}QToolButton:hover{background:#e64545}")
        head = QHBoxLayout(); head.setSpacing(8)
        self.name = ElideLabel(); _font(self.name, 17, True); self.sub = QLabel(); _font(self.sub, 10)
        self.sub.setAlignment(Qt.AlignRight | Qt.AlignVCenter); self.sub.setMaximumWidth(110)
        head.addWidget(self.name, 1); head.addWidget(self.sub)
        row = QHBoxLayout(); self.time = QLabel("0:00:00"); _font(self.time, 36, True)
        row.addWidget(self.time, 1); row.addWidget(self.stop)
        v.addLayout(head); v.addLayout(row)

    def set_state(self, co, secs, day_total):
        self.running = co is not None; self.stop.setVisible(self.running)
        if self.running:
            self.name.setText(co["name"]); sub = co.get("client_name") or ""; self.sub.setText(sub); self.sub.setVisible(bool(sub))
            self.time.setText(ui.hms(secs)); col, mut = "color:#ffffff;", "color:rgba(255,255,255,175);"
        else:
            self.name.setText("Nothing running"); self.sub.setText("today"); self.sub.setVisible(True)
            self.time.setText(ui.hms(day_total)); col, mut = "", "color:palette(placeholder-text);"
        self.name.setStyleSheet(col); self.time.setStyleSheet(col); self.sub.setStyleSheet(mut); self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
        p.setBrush(QColor(ui.theme_run()) if self.running else ui.tint(9, 16)); p.drawRoundedRect(self.rect(), 14, 14)


class MiniCard(ui._Clickable):
    """One idle charge code: name and today's time. Click to switch to it."""
    def __init__(self, win, co):
        super().__init__(lambda: win.start(co["id"]), radius=12); self.co = co
        v = QVBoxLayout(self); v.setContentsMargins(12, 8, 12, 8); v.setSpacing(0)
        self.name = ElideLabel(co["name"]); _font(self.name, 12, True)
        self.time = QLabel("0:00:00"); _font(self.time, 15)
        v.addWidget(self.name); v.addWidget(self.time)

    def set_secs(self, s):
        self.time.setText(ui.hms(s)); self.time.setStyleSheet("" if s else "color:palette(placeholder-text);")

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen); p.setBrush(ui.tint(9, 16))
        p.drawRoundedRect(self.rect(), 12, 12); super().paintEvent(e)


class WidgetWindow(QWidget):
    """Replaces the main window while in use; the expand button (or closing and reopening) brings the full app back."""
    def __init__(self, main):
        super().__init__(); self.main, self.ct = main, main.ct; self.setWindowTitle("ChargeTimer"); self.setWindowIcon(ui.app_icon())
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True); self.resize(340, 380); self.setMinimumWidth(260)
        v = QVBoxLayout(self); v.setContentsMargins(10, 8, 10, 10); v.setSpacing(8)
        top = QHBoxLayout(); top.setContentsMargins(4, 0, 0, 0); v.addLayout(top)
        self.day = QLabel(""); self.day.setStyleSheet("color:palette(placeholder-text);"); _font(self.day, 10)
        self.expand = QToolButton(); self.expand.setText("⤢"); self.expand.setAutoRaise(True); self.expand.setToolTip("Back to full window")
        self.expand.setCursor(Qt.PointingHandCursor); self.expand.clicked.connect(self.to_full); _font(self.expand, 14)
        top.addWidget(self.day, 1); top.addWidget(self.expand)
        self.active = ActiveRow(self); v.addWidget(self.active)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); v.addWidget(self.scroll, 1)
        self.holder = QWidget(); self.grid = QGridLayout(self.holder); self.grid.setContentsMargins(0, 0, 0, 0); self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignTop); self.scroll.setWidget(self.holder)
        self.cos, self.cards, self.run_id = [], {}, object()
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(1000)
        self.reload()

    def reload(self):
        """Re-read the pinned charge codes (call after the board changes)."""
        self.cos = self.ct.board(); self.run_id = object(); self.tick()

    def tick(self):
        a, b = ui.local_day_bounds(QDate.currentDate()); tot = self.ct.totals(a, b); run = self.ct.running()
        per_co = {}
        for (co_id, _tid), s in tot.items(): per_co[co_id] = per_co.get(co_id, 0) + s
        active_id = run["charge_object_id"] if run else None
        key = (active_id, tuple(c["id"] for c in self.cos))
        if key != getattr(self, "_key", None):  # rebuild the grid only when the layout would change
            self._key = key
            while self.grid.count():
                w = self.grid.takeAt(0).widget(); w.hide(); w.setParent(None); w.deleteLater()
            self.cards = {}
            for i, co in enumerate([c for c in self.cos if c["id"] != active_id]):
                m = MiniCard(self, co); self.cards[co["id"]] = m; self.grid.addWidget(m, i // 2, i % 2)
            self.grid.setColumnStretch(0, 1); self.grid.setColumnStretch(1, 1)
        for cid, m in self.cards.items(): m.set_secs(per_co.get(cid, 0))
        day = sum(tot.values()); co = next((c for c in self.cos if c["id"] == active_id), None)
        self.active.set_state(co, per_co.get(active_id, 0), day)
        self.day.setText(f"Today  {ui.hms(day)}" if co else "")

    def start(self, co_id):
        try: self.ct.start(co_id, None)
        except ui.ValidationError as e: return ui.QMessageBox.warning(self, "ChargeTimer", str(e))
        self.tick()

    def stop(self): self.ct.stop(); self.tick()

    def to_full(self):
        self.hide(); self.main.rebuild(); self.main.show(); self.main.raise_()
