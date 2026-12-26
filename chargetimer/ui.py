"""ChargeTimer main window (PySide6). Run: python -m chargetimer"""
import os, sys
from datetime import datetime, timezone, timedelta
from PySide6.QtCore import Qt, QTimer, QDate, QDateTime
from PySide6.QtGui import QAction, QFont, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QGridLayout, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView, QDialog,
    QFormLayout, QLineEdit, QCheckBox, QDialogButtonBox, QComboBox, QDateTimeEdit, QDateEdit, QMenu, QMessageBox,
    QAbstractItemView, QFrame, QToolButton, QScrollArea, QFileDialog, QSizePolicy, QStackedWidget)
from PySide6.QtGui import QFontMetrics, QPixmap, QPainter, QColor, QIcon
import json
from datetime import date as _date
from . import festive
from .db import ChargeTimer, ValidationError, fmt, parse, UNALLOCATED, SETTING_CHOICES, round_hours, format_hours


def app_icon():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets"); ic = QIcon()
    for n in (16, 32, 48, 64, 128, 256): ic.addFile(os.path.join(d, f"chargetimer-{n}.png"))
    return ic


def default_db_path():
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "ChargeTimer", "chargetimer.db")


def hms(sec):
    sec = max(0, int(sec)); return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def utc_to_qdt(s):  # stored UTC string -> local QDateTime
    return QDateTime.fromSecsSinceEpoch(int(parse(s).timestamp()))


def qdt_to_utc(q):
    return fmt(datetime.fromtimestamp(q.toSecsSinceEpoch(), tz=timezone.utc))


def local_day_bounds(qdate):
    """Local midnight to next local midnight, as aware UTC datetimes (DST-safe)."""
    a = QDateTime(qdate, QDateTime.currentDateTime().time().fromMSecsSinceStartOfDay(0))
    b = QDateTime(qdate.addDays(1), a.time())
    f = lambda q: datetime.fromtimestamp(q.toSecsSinceEpoch(), tz=timezone.utc)
    return f(a), f(b)


class FieldsDialog(QDialog):
    def __init__(self, parent, title, name="", code=None, code_label="Code (optional)", code_locked=False, active=None):
        super().__init__(parent); self.setWindowTitle(title)
        f = QFormLayout(self); self.name = QLineEdit(name); f.addRow("Name", self.name)
        self.code = None
        if code is not None:
            self.code = QLineEdit(code); self.code.setEnabled(not code_locked); f.addRow(code_label, self.code)
        self.active = None
        if active is not None:
            self.active = QCheckBox("Active (uncheck to archive)"); self.active.setChecked(active); f.addRow(self.active)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb); self.name.setFocus()


class EntryDialog(QDialog):
    def __init__(self, parent, ct, entry):
        super().__init__(parent); self.ct, self.entry, self.deleted = ct, entry, False
        self.setWindowTitle("Edit entry"); f = QFormLayout(self)
        self.co = QComboBox(); self.task = QComboBox()
        for co in ct.list_charge_objects(include_inactive=True): self.co.addItem(co["name"], co["id"])
        self.co.setCurrentIndex(self.co.findData(entry["charge_object_id"]))
        self.co.currentIndexChanged.connect(lambda: self._fill_tasks(None)); self._fill_tasks(entry["task_id"])
        self.start = QDateTimeEdit(utc_to_qdt(entry["start"])); self.start.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.end = None
        f.addRow("Charge object", self.co); f.addRow("Task", self.task); f.addRow("Start", self.start)
        if entry["end"]:
            self.end = QDateTimeEdit(utc_to_qdt(entry["end"])); self.end.setDisplayFormat("yyyy-MM-dd HH:mm:ss"); f.addRow("End", self.end)
        else:
            f.addRow("End", QLabel("running"))
        self.note = QLineEdit(entry.get("note", "")); f.addRow("Note", self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        d = QPushButton("Delete entry"); d.clicked.connect(self._delete); bb.addButton(d, QDialogButtonBox.DestructiveRole)
        f.addRow(bb)

    def _fill_tasks(self, select):
        self.task.clear()
        for t in self.ct.get_charge_object(self.co.currentData())["tasks"]:
            self.task.addItem(t["name"], t["id"])
        if select: self.task.setCurrentIndex(self.task.findData(select))

    def _delete(self):
        self.deleted = True; self.accept()

    def values(self):
        v = dict(charge_object_id=self.co.currentData(), task_id=self.task.currentData(),
                 start=qdt_to_utc(self.start.dateTime()), note=self.note.text() or None)
        if self.end: v["end"] = qdt_to_utc(self.end.dateTime())
        return v



def dots_icon():
    """Three vertical dots (kebab menu)."""
    pm = QPixmap(28, 28); pm.fill(Qt.transparent); p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QApplication.palette().buttonText().color()); p.setPen(Qt.NoPen)  # follows light/dark theme
    for i in range(3): p.drawEllipse(11, 4 + i * 8, 6, 6)
    p.end(); return QIcon(pm)


def _pal(window, text, base, alt, button, highlight, placeholder, link, disabled, run, dot):
    return {"Window": window, "WindowText": text, "Base": base, "AlternateBase": alt, "Text": text, "Button": button,
            "ButtonText": text, "ToolTipBase": button, "ToolTipText": text, "Highlight": highlight, "HighlightedText": "#ffffff",
            "PlaceholderText": placeholder, "Link": link, "Disabled": disabled, "run": run, "dot": dot}


# "run" = fill of the card being timed (white text on top), "dot" = its running marker
THEMES = {
    "light":    _pal("#ffffff", "#000000", "#ffffff", "#f5f5f5", "#f0f0f0", "#2a78c8", "#6b6b6b", "#0b57d0", "#9a9a9a", "#165B33", "#9BE7B0"),
    "dark":     _pal("#262a30", "#e8eaed", "#1b1e23", "#262a30", "#333840", "#3b82c4", "#8b929c", "#6cb0f0", "#7a818b", "#165B33", "#9BE7B0"),
    "ocean":    _pal("#eaf4fa", "#0b2a3c", "#ffffff", "#dfeef7", "#d6e8f3", "#0e7490", "#55768a", "#0369a1", "#8fa8b7", "#0b5f7a", "#a5f3fc"),
    "midnight": _pal("#14172b", "#e6e8ff", "#0e1020", "#1a1e38", "#232845", "#5b63e6", "#8a8fb5", "#a5b4fc", "#6a6f93", "#4338ca", "#c7d2fe"),
    "sunset":   _pal("#fff4e8", "#3a2418", "#fffdf9", "#fdeedd", "#f9e0c6", "#c2410c", "#8a6a55", "#b45309", "#b9a090", "#b3400d", "#fed7aa"),
    "festive":  _pal("#12261d", "#f6f1e7", "#0d1c15", "#183226", "#21402f", "#c62828", "#a3bcae", "#ffb4a8", "#7f9a8a", "#b71c1c", "#ffd9a0"),
}
THEME_LABELS = {"light": "Light", "dark": "Dark", "ocean": "Ocean", "midnight": "Midnight", "sunset": "Sunset"}
_CURRENT = ["light"]


def festive_season(d=None):
    """Which holiday the Festive theme shows. [ASSUMPTION] Only Christmas is drawn so far; every date maps to it."""
    return "christmas"


FESTIVE_LABELS = {"christmas": "Festive (Christmas)"}


def theme_label(key):
    return FESTIVE_LABELS[festive_season()] if key == "festive" else THEME_LABELS[key]


def theme_run(): return THEMES[_CURRENT[0]]["run"]
def theme_dot(): return THEMES[_CURRENT[0]]["dot"]
def is_festive(): return _CURRENT[0] == "festive"


def apply_theme(app, name):
    """Fusion style + explicit palette so every theme looks identical on Windows and Linux."""
    from PySide6.QtGui import QPalette
    _CURRENT[0] = name if name in THEMES else "light"
    app.setStyle("Fusion"); cols = THEMES[_CURRENT[0]]; p = QPalette()
    for role in ("Window", "WindowText", "Base", "AlternateBase", "Text", "Button", "ButtonText", "ToolTipBase",
                 "ToolTipText", "Highlight", "HighlightedText", "PlaceholderText", "Link"):
        p.setColor(getattr(QPalette, role), QColor(cols[role]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(cols["Disabled"]))
    app.setPalette(p)


MODE_LABELS = {"standard": "Standard rounding (nearest)", "ceiling": "Ceiling (always up)", "floor": "Floor (always down)"}
INC_LABELS = {"0": "No rounding (exact)", "1": "Whole number", "0.5": "0.5 hour", "0.25": "0.25 hour", "0.1": "0.1 hour"}


class SettingsDialog(QDialog):
    def __init__(self, parent, ct):
        super().__init__(parent); self.ct = ct; self.setWindowTitle("Settings"); v = QVBoxLayout(self)
        cur = ct.get_settings()
        f = QFormLayout(); f.setVerticalSpacing(10)
        self.theme = QComboBox(); [self.theme.addItem(theme_label(k), k) for k in SETTING_CHOICES["theme"]]
        self.theme.setCurrentIndex(self.theme.findData(cur["theme"])); f.addRow("Color theme", self.theme)
        self.week = QComboBox(); [self.week.addItem(k.capitalize(), k) for k in SETTING_CHOICES["week_start"]]
        self.week.setCurrentIndex(self.week.findData(cur["week_start"])); f.addRow("Work week begins on", self.week)
        v.addWidget(self._head("Appearance")); v.addLayout(f); v.addSpacing(10)
        f2 = QFormLayout(); f2.setVerticalSpacing(10)
        self.mode = QComboBox(); [self.mode.addItem(MODE_LABELS[k], k) for k in SETTING_CHOICES["rounding_mode"]]
        self.mode.setCurrentIndex(self.mode.findData(cur["rounding_mode"])); f2.addRow("Rounding behavior", self.mode)
        self.inc = QComboBox(); [self.inc.addItem(INC_LABELS[k], k) for k in SETTING_CHOICES["rounding_increment"]]
        self.inc.setCurrentIndex(self.inc.findData(cur["rounding_increment"])); f2.addRow("Rounding to nearest", self.inc)
        v.addWidget(self._head("Rounding")); v.addLayout(f2); v.addSpacing(8)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); v.addWidget(bb)

    @staticmethod
    def _head(txt):
        l = QLabel(txt); f = l.font(); f.setPointSize(14); f.setBold(True); l.setFont(f); return l

    def save(self):
        self.ct.set_setting("theme", self.theme.currentData()); self.ct.set_setting("rounding_mode", self.mode.currentData())
        self.ct.set_setting("rounding_increment", self.inc.currentData()); self.ct.set_setting("week_start", self.week.currentData())


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


class ChargeObjectDialog(QDialog):
    def __init__(self, parent, ct, co=None):
        super().__init__(parent); co = co or {}; self.ct = ct; self.setWindowTitle("Edit charge object" if co else "Create charge object")
        f = QFormLayout(self)
        self.name = QLineEdit(co.get("name", "")); f.addRow("Name", self.name)
        self.client = QComboBox(); self.client.setEditable(True); self.client.addItems([c["name"] for c in ct.list_clients()])
        self.client.setCurrentText(co.get("client_name", ct.get_client("0000")["name"]))
        f.addRow("Client (type a new name to create one)", self.client)
        self.code = QLineEdit(co.get("code", "")); f.addRow("Charge code (optional)", self.code)
        self.fav = QCheckBox("Favorite (listed first in Quick Add)"); self.fav.setChecked(co.get("favorite", False)); f.addRow(self.fav)
        self.vfrom = QLineEdit(co.get("valid_from", "")); self.vfrom.setPlaceholderText("YYYY-MM-DD, blank = no start"); f.addRow("Valid from", self.vfrom)
        self.vto = QLineEdit(co.get("valid_to", "")); self.vto.setPlaceholderText("YYYY-MM-DD, blank = no end"); f.addRow("Valid to", self.vto)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb); self.name.setFocus()

    def values(self):
        return dict(name=self.name.text().strip(), client_id=self.ct.resolve_client(self.client.currentText()),
                    code=self.code.text().strip() or None, favorite=self.fav.isChecked(),
                    valid_from=self.vfrom.text().strip() or None, valid_to=self.vto.text().strip() or None)


class QuickAddDialog(QDialog):
    """Popup: name/ID field + scrollable list of valid charge objects (favorites first)."""
    def __init__(self, parent, ct):
        super().__init__(parent); self.ct = ct; self.chosen = None
        self.setWindowTitle("Quick add"); self.resize(380, 460); v = QVBoxLayout(self)
        self.field = QLineEdit(); self.field.setPlaceholderText("Search name, client or code…"); self.field.setMinimumHeight(34); v.addWidget(self.field)
        self.lst = QListWidget(); self.lst.setFrameShape(QFrame.NoFrame); self.lst.setSpacing(2); self.lst.setStyleSheet("QListWidget::item{padding:6px 8px;border-radius:8px}QListWidget::item:selected{background:palette(highlight);color:palette(highlighted-text)}")
        lf = self.lst.font(); lf.setPointSize(12); self.lst.setFont(lf); v.addWidget(self.lst, 1)
        row = QHBoxLayout(); v.addLayout(row)
        self.qa = QPushButton("Quick add…"); self.qa.setToolTip("Create a new charge object from the text above")
        self.qa.clicked.connect(self.quick_create); row.addWidget(self.qa); row.addStretch(1)
        add = QPushButton("Add card"); add.setDefault(True); add.clicked.connect(self.pick); row.addWidget(add)
        self.field.textChanged.connect(self.refill); self.lst.itemDoubleClicked.connect(lambda _: self.pick())
        self.refill(); self.field.setFocus()

    def refill(self):
        self.lst.clear()
        for co in self.ct.list_valid_charge_objects(today_str(), self.field.text()):
            sub = " · ".join(x for x in (co["client_name"], co.get("code")) if x)
            it = QListWidgetItem(("★  " if co.get("favorite") else "") + co["name"] + f"\n{sub}"); it.setData(Qt.UserRole, co["id"]); self.lst.addItem(it)
        if self.lst.count(): self.lst.setCurrentRow(0)

    def pick(self):
        it = self.lst.currentItem()
        if it: self.chosen = it.data(Qt.UserRole); self.accept()

    def quick_create(self):
        name = self.field.text().strip()
        if not name: return QMessageBox.information(self, "Quick add", "Type a name first, then press Quick add.")
        d = QDialog(self); d.setWindowTitle("Quick add: client"); f = QFormLayout(d)
        cb = QComboBox(); cb.setEditable(True); cb.addItems([c["name"] for c in self.ct.list_clients()])
        cb.setCurrentText(self.ct.get_client("0000")["name"]); f.addRow(f'Client for "{name}" (type a new name to create one)', cb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); f.addRow(bb)
        if d.exec():
            self.chosen = self.ct.add_charge_object(name, client_id=self.ct.resolve_client(cb.currentText()))["id"]; self.accept()


class ManageDialog(QDialog):
    def __init__(self, parent, ct):
        super().__init__(parent); self.ct = ct; self.changed = False
        self.setWindowTitle("Manage charge objects"); self.resize(520, 460); v = QVBoxLayout(self)
        self.lst = QListWidget(); self.lst.setFrameShape(QFrame.NoFrame); self.lst.setSpacing(1); v.addWidget(self.lst, 1); row = QHBoxLayout(); v.addLayout(row)
        for txt, fn in (("Create…", self.create), ("Edit…", self.edit), ("Enable / Disable", self.toggle), ("Upload JSON…", self.upload)):
            b = QPushButton(txt); b.clicked.connect(fn); row.addWidget(b)
        self.lst.itemDoubleClicked.connect(lambda _: self.edit()); self.fill()

    def fill(self):
        self.lst.clear()
        for co in self.ct.list_charge_objects(include_inactive=True):
            txt = co["name"] + f' — {co["client_name"]}' + (f' [{co["code"]}]' if co.get("code") else "") + ("" if co["active"] else "   (disabled)")
            it = QListWidgetItem(txt); it.setData(Qt.UserRole, co["id"]); self.lst.addItem(it)

    def cur(self):
        it = self.lst.currentItem(); return it.data(Qt.UserRole) if it else None

    def create(self):
        d = ChargeObjectDialog(self, self.ct)
        if d.exec():
            try: self.ct.add_charge_object(**d.values())
            except ValidationError as e: return QMessageBox.warning(self, "ChargeTimer", str(e))
            self.changed = True; self.fill()

    def edit(self):
        i = self.cur()
        if not i: return
        d = ChargeObjectDialog(self, self.ct, self.ct.get_charge_object(i, False))
        if d.exec():
            try: self.ct.update_charge_object(i, **d.values())
            except ValidationError as e: return QMessageBox.warning(self, "ChargeTimer", str(e))
            self.changed = True; self.fill()

    def toggle(self):
        i = self.cur()
        if not i: return
        co = self.ct.get_charge_object(i, False); self.ct.update_charge_object(i, active=not co["active"])
        self.changed = True; self.fill()

    def upload(self):
        path, _ = QFileDialog.getOpenFileName(self, "Upload charge_objects JSON", "", "JSON (*.json)")
        if not path: return
        try:
            with open(path, encoding="utf-8") as fh: n = self.ct.import_charge_objects(json.load(fh))
        except (OSError, ValueError, KeyError, TypeError) as e:
            return QMessageBox.warning(self, "ChargeTimer", f"Could not import: {e}")
        QMessageBox.information(self, "ChargeTimer", f"Imported {n} new charge object(s). Existing ids were skipped.")
        self.changed = True; self.fill()


class ManageClientsDialog(QDialog):
    def __init__(self, parent, ct):
        super().__init__(parent); self.ct = ct; self.setWindowTitle("Manage client objects"); self.resize(440, 400); v = QVBoxLayout(self)
        self.lst = QListWidget(); self.lst.setFrameShape(QFrame.NoFrame); self.lst.setSpacing(1); v.addWidget(self.lst, 1); row = QHBoxLayout(); v.addLayout(row)
        for txt, fn in (("Create…", self.create), ("Rename…", self.rename), ("Enable / Disable", self.toggle)):
            b = QPushButton(txt); b.clicked.connect(fn); row.addWidget(b)
        self.lst.itemDoubleClicked.connect(lambda _: self.rename()); self.fill()
        hint = QLabel("The first client is your own company."); hint.setEnabled(False); v.addWidget(hint)

    def fill(self):
        self.lst.clear()
        for c in self.ct.list_clients(include_inactive=True):
            it = QListWidgetItem(c["name"] + ("   (disabled)" if not c["active"] else "")); it.setData(Qt.UserRole, c["client_id"]); self.lst.addItem(it)

    def cur(self):
        it = self.lst.currentItem(); return it.data(Qt.UserRole) if it else None

    def _name(self, title, name=""):
        d = FieldsDialog(self, title, name)
        return d.name.text().strip() if d.exec() else None

    def create(self):
        n = self._name("Create client")
        if n:
            try: self.ct.add_client(n)
            except ValidationError as e: return QMessageBox.warning(self, "ChargeTimer", str(e))
            self.fill()

    def rename(self):
        i = self.cur()
        if not i: return
        n = self._name("Rename client", self.ct.get_client(i)["name"])
        if n:
            try: self.ct.update_client(i, name=n)
            except ValidationError as e: return QMessageBox.warning(self, "ChargeTimer", str(e))
            self.fill()

    def toggle(self):
        i = self.cur()
        if not i: return
        try: self.ct.update_client(i, active=not self.ct.get_client(i)["active"])
        except ValidationError as e: return QMessageBox.warning(self, "ChargeTimer", str(e))
        self.fill()


class ManualDialog(QDialog):
    """[ASSUMPTION] 'Manual mode' = review the day's entries and add/edit/delete them by hand."""
    def __init__(self, parent, ct):
        super().__init__(parent); self.ct = ct; self.setWindowTitle("Manual mode"); self.resize(760, 460); v = QVBoxLayout(self)
        nav = QHBoxLayout(); v.addLayout(nav)
        self.date = QDateEdit(QDate.currentDate()); self.date.setCalendarPopup(True); self.date.dateChanged.connect(self.fill)
        prev = QPushButton("◀"); prev.clicked.connect(lambda: self.date.setDate(self.date.date().addDays(-1)))
        nxt = QPushButton("▶"); nxt.clicked.connect(lambda: self.date.setDate(self.date.date().addDays(1)))
        add = QPushButton("+ Add entry"); add.clicked.connect(self.add)
        for w in (prev, self.date, nxt): nav.addWidget(w)
        nav.addStretch(1); nav.addWidget(add)
        self.t = QTableWidget(0, 5); self.t.setHorizontalHeaderLabels(["Charge object", "Task", "Start", "End", "Duration"])
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers); self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch); self.t.verticalHeader().hide()
        self.t.cellDoubleClicked.connect(self.edit); v.addWidget(self.t); v.addWidget(QLabel("Double-click an entry to edit or delete it."))
        self.fill()

    def names(self):
        out = {}
        for co in self.ct.list_charge_objects(include_inactive=True):
            for t in co["tasks"]: out[t["id"]] = (co["name"], t["name"])
        return out

    def fill(self, *_):
        a, b = local_day_bounds(self.date.date()); names = self.names(); ents = self.ct.list_entries(a, b); self.t.setRowCount(len(ents))
        for i, e in enumerate(ents):
            end = parse(e["end"]) if e["end"] else datetime.now(timezone.utc)
            vals = (*names[e["task_id"]], utc_to_qdt(e["start"]).toString("yyyy-MM-dd HH:mm:ss"),
                    utc_to_qdt(e["end"]).toString("yyyy-MM-dd HH:mm:ss") if e["end"] else "running", hms((end - parse(e["start"])).total_seconds()))
            for j, txt in enumerate(vals):
                it = QTableWidgetItem(txt); it.setData(Qt.UserRole, e["id"]); self.t.setItem(i, j, it)

    def edit(self, row, _c):
        eid = self.t.item(row, 0).data(Qt.UserRole); e = next(x for x in self.ct.list_entries() if x["id"] == eid)
        d = EntryDialog(self, self.ct, e)
        if d.exec():
            try:
                if d.deleted: self.ct.delete_entry(eid)
                else: self.ct.edit_entry(eid, **d.values())
            except ValidationError as ex: return QMessageBox.warning(self, "ChargeTimer", str(ex))
            self.fill()

    def add(self):
        cos = self.ct.list_valid_charge_objects(today_str())
        if not cos: return QMessageBox.information(self, "ChargeTimer", "No valid charge objects yet.")
        t0 = cos[0]["tasks"][0]
        base = QDateTime(self.date.date(), QDateTime.currentDateTime().time().fromMSecsSinceStartOfDay(9 * 3600 * 1000))
        e = self.ct.add_entry(cos[0]["id"], t0["id"], qdt_to_utc(base), qdt_to_utc(base.addSecs(3600)))
        self.fill()


def is_dark(w=None):
    return QApplication.palette().window().color().lightness() < 128


def tint(alpha_on_white, alpha_on_dark=None):
    """Subtle fill for idle surfaces that works in both themes."""
    return QColor(255, 255, 255, alpha_on_dark if alpha_on_dark is not None else 14) if is_dark() else QColor(0, 0, 0, alpha_on_white)


def task_label(t):
    return t["name"]  # the 4-digit task code is bookkeeping, not something to read at a glance


class _Clickable(QWidget):
    """A plain widget that reports left clicks and shows a hover highlight."""
    def __init__(self, on_click, on_menu=None, radius=10):
        super().__init__(); self._click, self._menu, self._hover, self._r = on_click, on_menu, False, radius
        self.setCursor(Qt.PointingHandCursor); self.setAttribute(Qt.WA_Hover)
        if on_menu: self.setContextMenuPolicy(Qt.CustomContextMenu); self.customContextMenuRequested.connect(lambda p: on_menu(self.mapToGlobal(p)))

    def enterEvent(self, e): self._hover = True; self.update()
    def leaveEvent(self, e): self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()): self._click()

    def paintEvent(self, e):
        if self._hover:
            p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 28) if getattr(self, "on_green", False) else tint(10, 22))
            p.drawRoundedRect(self.rect(), self._r, self._r)


class TaskRow(_Clickable):
    def __init__(self, card, task):
        super().__init__(lambda: card.win.start(card.co["id"], task["id"]),
                         lambda g: card.task_menu(task, g), radius=8)
        self.task = task; h = QHBoxLayout(self); h.setContentsMargins(26, 5, 12, 5)
        self.name = QLabel(task_label(task)); self.time = QLabel("0:00:00"); self.time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        f = self.time.font(); f.setPointSize(12); self.time.setFont(f)
        h.addWidget(self.name, 1); h.addWidget(self.time); self.running = False; self.on_green = False

    def set_state(self, secs, running, on_green):
        self.running, self.on_green = running, on_green
        self.time.setText(hms(secs)); fg = "#ffffff" if on_green else ""; muted = "rgba(255,255,255,170)" if on_green else ""
        dim = secs == 0 and not running
        for lab, big in ((self.name, False), (self.time, True)):
            f = lab.font(); f.setBold(running); f.setPointSize(12 if big else 11); lab.setFont(f)
            col = muted if (dim and not running) else fg
            lab.setStyleSheet(f"color:{col};" if col else ("color:palette(placeholder-text);" if dim else ""))
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.running:  # filled dot marks the task being timed
            p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme_dot()) if self.on_green else QColor(theme_run()))
            p.drawEllipse(10, self.height() // 2 - 4, 8, 8)


class Card(QFrame):
    """One charge code. Name + big time on top, tasks beneath as plain rows (no grid lines)."""
    def __init__(self, win, co):
        super().__init__(); self.win, self.co = win, co; self.on = False
        self.setObjectName("card"); self.setAttribute(Qt.WA_StyledBackground, False)
        v = QVBoxLayout(self); v.setContentsMargins(8, 8, 8, 6); v.setSpacing(2)
        self.head = _Clickable(lambda: win.start(co["id"], None), self.menu, radius=12)
        hl = QHBoxLayout(self.head); hl.setContentsMargins(12, 8, 12, 8); hl.setSpacing(10)
        left = QVBoxLayout(); left.setSpacing(1)
        self.name = QLabel(co["name"]); nf = self.name.font(); nf.setPointSize(16); nf.setBold(True); self.name.setFont(nf)
        sub = " · ".join(x for x in (co.get("client_name"), co.get("code")) if x)
        self.sub = QLabel(sub); sf = self.sub.font(); sf.setPointSize(10); self.sub.setFont(sf); self.sub.setVisible(bool(sub))
        left.addWidget(self.name); left.addWidget(self.sub)
        right = QVBoxLayout(); right.setSpacing(0)
        self.time = QLabel("0:00:00"); self.time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        tf = QFont(self.time.font()); tf.setPointSize(26); tf.setBold(True); self.time.setFont(tf)
        self.rounded = QLabel(""); self.rounded.setAlignment(Qt.AlignRight); rf = self.rounded.font(); rf.setPointSize(10); self.rounded.setFont(rf)
        right.addWidget(self.time); right.addWidget(self.rounded)
        self.dot = QLabel("●"); self.dot.setStyleSheet(f"color:{theme_dot()};font-size:14px;"); self.dot.setVisible(False)
        hl.addWidget(self.dot); hl.addLayout(left, 1); hl.addLayout(right)
        v.addWidget(self.head)
        self.tasks = [t for t in co["tasks"] if t["active"]]; self.rows = {}
        self.multi = len(self.tasks) > 1
        for t in (self.tasks if self.multi else []):
            r = TaskRow(self, t); self.rows[t["id"]] = r; v.addWidget(r)
        self.plus = QPushButton("＋ task"); self.plus.setFlat(True); self.plus.setCursor(Qt.PointingHandCursor)
        self.plus.setToolTip("Add task"); self.plus.clicked.connect(lambda: win.add_task(co["id"])); v.addWidget(self.plus, 0, Qt.AlignLeft)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme_run()) if self.on else tint(9, 16)); p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)

    def menu(self, gpos):
        m = QMenu(self); m.addAction("Edit charge object…", lambda: self.win.edit_co(self.co["id"])); m.addAction("Remove card", lambda: self.win.unpin(self.co["id"])); m.exec(gpos)

    def task_menu(self, task, gpos):
        m = QMenu(self); m.addAction("Edit task…", lambda: self.win.edit_task(self.co["id"], task["id"])); m.exec(gpos)

    def update_times(self, per_task, running_task, rounded=None):
        total = sum(per_task.get(t["id"], 0) for t in self.co["tasks"])
        on = self.on = running_task is not None
        self.head.on_green = on; self.time.setText(hms(total)); self.dot.setVisible(on)
        fg = "color:#ffffff;" if on else ""; mut = "color:rgba(255,255,255,175);" if on else "color:palette(placeholder-text);"
        self.name.setStyleSheet(fg); self.sub.setStyleSheet(mut)
        idle0 = total == 0 and not on
        self.time.setStyleSheet(fg if (on or not idle0) else "color:palette(placeholder-text);")
        self.rounded.setText(f"≈ {rounded:.2f} h" if rounded is not None else ""); self.rounded.setVisible(rounded is not None); self.rounded.setStyleSheet(mut)
        self.plus.setStyleSheet("QPushButton{border:none;padding:2px 10px;%s}" % ("color:rgba(255,255,255,175);" if on else "color:palette(placeholder-text);"))
        for t in self.tasks:
            if t["id"] in self.rows:
                secs = per_task.get(t["id"], 0); run = t["id"] == running_task
                self.rows[t["id"]].set_state(secs, run, on)
                # an empty, idle Unallocated bucket is noise: hide it until it has time
                self.rows[t["id"]].setVisible(not (t["task_code"] == UNALLOCATED and secs == 0 and not run))
        self.update()


class WeekView(QWidget):
    """Week view: a column per day, a row per charge object, day totals in the first row, code totals in the last column."""
    def __init__(self, win):
        super().__init__(); self.win = win; self.ct = win.ct; self.anchor = _date.today(); v = QVBoxLayout(self)
        nav = QHBoxLayout(); v.addLayout(nav)
        for txt, fn in (("◀", lambda: self.shift(-7)), ("This week", self.this_week), ("▶", lambda: self.shift(7))):
            b = QPushButton(txt); b.clicked.connect(fn); nav.addWidget(b)
        self.range = QLabel(""); f = self.range.font(); f.setBold(True); f.setPointSize(13); self.range.setFont(f); f.setPointSize(16); self.range.setFont(f)
        nav.addSpacing(12); nav.addWidget(self.range); nav.addStretch(1)
        self.note = QLabel(""); nav.addWidget(self.note)
        ex = QPushButton("Export to CSV"); ex.clicked.connect(self.export); nav.addWidget(ex)
        self.t = QTableWidget(0, 9); self.t.setEditTriggers(QAbstractItemView.NoEditTriggers); self.t.setSelectionMode(QAbstractItemView.NoSelection)
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch); self.t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.t.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeToContents); self.t.verticalHeader().hide(); v.addWidget(self.t, 1)
        self.t.setShowGrid(False); self.t.setFrameShape(QFrame.NoFrame); self.t.setFocusPolicy(Qt.NoFocus)
        self.t.horizontalHeader().setHighlightSections(False); self.t.horizontalHeader().setFixedHeight(40)
        self.t.setStyleSheet("QTableWidget{font-size:14px}QTableWidget::item{padding:8px 10px}"
                             "QHeaderView::section{border:none;background:transparent;font-weight:bold;font-size:12px;padding:6px 10px;color:palette(placeholder-text)}")
        v.setSpacing(10)

    def shift(self, days): self.anchor += timedelta(days=days); self.refresh()
    def this_week(self): self.anchor = _date.today(); self.refresh()

    def cell(self, hrs):
        return format_hours(hrs, self.rep["increment"])  # rounded decimal hours only, per the user's settings

    def refresh(self):
        r = self.ct.week_report(self.anchor); self.rep = r; days = [_date.fromisoformat(d) for d in r["days"]]
        self.range.setText(f'{days[0].strftime("%b %d")} – {days[6].strftime("%b %d, %Y")}')
        self.note.setText("hours" + (f' · {r["rounding"]}' if r["rounded"] else "")); self.note.setStyleSheet("color:palette(placeholder-text);")
        self.t.setRowCount(1 + len(r["rows"]))
        self.t.setHorizontalHeaderLabels(["Charge code", *[d.strftime("%a %m/%d") for d in days], "Total"])
        bold = QFont(); bold.setBold(True); today = _date.today()
        def put(row, col, txt, b=False, right=True, tip=None):
            it = QTableWidgetItem(txt); it.setTextAlignment((Qt.AlignRight if right else Qt.AlignLeft) | Qt.AlignVCenter)
            if b: it.setFont(bold)
            if txt == "–": it.setForeground(QApplication.palette().placeholderText())
            if 1 <= col <= 7 and days[col - 1] == today: it.setBackground(tint(10, 20))  # today's column stands out
            if row == 0: it.setBackground(tint(10, 20))
            if tip: it.setToolTip(tip)
            self.t.setItem(row, col, it)
        put(0, 0, "All codes", True, False)
        for i in range(7): put(0, 1 + i, self.cell(r["day_hours"][i]) if r["day_hours"][i] else "–", True)
        put(0, 8, self.cell(r["total_hours"]), True)
        for i, row in enumerate(r["rows"], 1):
            sub = " · ".join(x for x in (row["client_name"], row["code"]) if x)
            put(i, 0, row["name"] + (f"\n{sub}" if sub else ""), True, False)
            for d in range(7): put(i, 1 + d, self.cell(row["hours"][d]) if row["seconds"][d] else "–")
            put(i, 8, self.cell(row["total_hours"]), True)
        self.t.resizeRowsToContents()

    def export(self):
        self.refresh(); start = self.rep["days"][0]
        path, _ = QFileDialog.getSaveFileName(self, "Export week to CSV", f"chargetimer-week-{start}.csv", "CSV (*.csv)")
        if not path: return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh: fh.write(self.ct.week_csv(self.rep))
        except OSError as e: return QMessageBox.warning(self, "ChargeTimer", f"Could not save: {e}")
        QMessageBox.information(self, "ChargeTimer", f"Saved {path}")


class DecorRoot(QWidget):
    """Central widget; paints the Festive theme's lights and snow behind the normal controls."""
    def __init__(self):
        super().__init__(); self.phase = 0; self.show_scene = True

    def paintEvent(self, e):
        if not is_festive(): return
        p = QPainter(self); festive.draw_lights(p, self.width(), self.phase)
        if self.show_scene: festive.draw_scene(p, self.width(), self.height())


class MainWindow(QMainWindow):
    def __init__(self, ct):
        super().__init__(); self.ct = ct; self.cards = []; self.setWindowTitle("ChargeTimer"); self.resize(900, 720)
        root = self.root = DecorRoot(); self.setCentralWidget(root); v = self.vbox = QVBoxLayout(root)
        top = QHBoxLayout(); v.addLayout(top)
        self.menu_btn = QToolButton(); self.menu_btn.setIcon(dots_icon()); self.menu_btn.setIconSize(self.menu_btn.iconSize() * 1.6); self.menu_btn.setStyleSheet("QToolButton::menu-indicator{image:none}")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup); self.menu_btn.setToolTip("Menu")
        m = QMenu(self); m.addAction("Manage charge objects…", self.manage); m.addAction("Manage client objects…", self.manage_clients); m.addAction("Manual mode…", self.manual)
        m.addAction("Compact widget", self.show_widget)
        views = m.addMenu("Views")  # submenu opens on hover
        self.view_actions = {}
        for key, label in (("timer", "Timer"), ("week", "Week")):
            a = views.addAction(label); a.setCheckable(True); a.triggered.connect(lambda _=False, k=key: self.set_view(k)); self.view_actions[key] = a
        m.addSeparator(); m.addAction("Settings…", self.settings_dialog); self.menu_btn.setMenu(m)
        self.day = QLabel("0:00:00"); self.day.setAlignment(Qt.AlignCenter); df = QFont(self.day.font()); df.setPointSize(38); df.setBold(True); self.day.setFont(df)
        self.day.setToolTip("Total time today")
        self.day_cap = QLabel("TODAY"); self.day_cap.setAlignment(Qt.AlignCenter); cf = self.day_cap.font(); cf.setPointSize(9); cf.setLetterSpacing(QFont.AbsoluteSpacing, 2); self.day_cap.setFont(cf)
        self.day_cap.setStyleSheet("color:palette(placeholder-text);")
        plus = self.plus_btn = QToolButton(); plus.setText("＋"); plus.setToolTip("Quick Add"); plus.clicked.connect(self.quick_add)
        plus.setCursor(Qt.PointingHandCursor); plus.setFixedSize(48, 48)
        plus.setStyleSheet("QToolButton{background:palette(highlight);color:white;border:none;border-radius:24px;font-size:26px}QToolButton:hover{background:palette(link)}")
        self.day_r = QLabel(""); self.day_r.setAlignment(Qt.AlignCenter); self.day_r.setStyleSheet("color:palette(placeholder-text);")
        mid = QVBoxLayout(); mid.setSpacing(0); mid.addWidget(self.day_cap); mid.addWidget(self.day); mid.addWidget(self.day_r)
        self.menu_btn.setAutoRaise(True); self.menu_btn.setFixedSize(48, 48)
        top.addWidget(self.menu_btn, 0, Qt.AlignTop); top.addLayout(mid, 1); top.addWidget(plus, 0, Qt.AlignTop)
        v.setSpacing(10)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.NoFrame)
        self.week = WeekView(self); self.stack = QStackedWidget(); self.stack.addWidget(self.scroll); self.stack.addWidget(self.week); v.addWidget(self.stack, 1)
        self.holder = QWidget(); self.grid = QGridLayout(self.holder); self.grid.setAlignment(Qt.AlignTop); self.grid.setSpacing(14); self.grid.setContentsMargins(0, 4, 0, 4); self.scroll.setWidget(self.holder)
        self.empty = QLabel("Tap ＋ to add your first charge code"); self.empty.setAlignment(Qt.AlignCenter)
        ef = self.empty.font(); ef.setPointSize(15); self.empty.setFont(ef); self.empty.setStyleSheet("color:palette(placeholder-text);padding:60px")
        self.bot_w = QWidget(); bot = QHBoxLayout(self.bot_w); bot.setContentsMargins(0, 0, 0, 0); v.addWidget(self.bot_w)
        self.stop_btn = QPushButton("■   Stop"); self.stop_btn.setMinimumSize(150, 54); self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.setStyleSheet("QPushButton{background:#d33;color:white;font-weight:bold;font-size:17px;border:none;border-radius:27px}"
                                    "QPushButton:hover{background:#e64545}QPushButton:disabled{background:rgba(214,51,51,70);color:rgba(255,255,255,150)}")
        self.stop_btn.clicked.connect(self.stop); bot.addWidget(self.stop_btn); bot.addStretch(1)
        QShortcut(QKeySequence("Escape"), self, activated=self.stop)
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(1000)
        self.twinkle = QTimer(self); self.twinkle.timeout.connect(self.twinkle_step)
        self.view = "timer"; self.apply_decor(); self.rebuild(); self.set_view("timer")

    def apply_decor(self):
        """Festive theme: reserve room for the lights up top and the snow below, and start the twinkle."""
        f = is_festive(); self.vbox.setContentsMargins(18, 14 + (festive.LIGHTS_H - 8 if f else 0), 18, 16 + (10 if f else 0))
        if f: self.twinkle.start(900)
        else: self.twinkle.stop()
        self.root.update()

    def twinkle_step(self):
        self.root.phase ^= 1; self.root.update(0, 0, self.root.width(), festive.LIGHTS_H + 6)

    def error(self, e): QMessageBox.warning(self, "ChargeTimer", str(e))

    def rebuild(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget(); w.setParent(None); w.deleteLater()
        self.cards = [Card(self, co) for co in self.ct.board()]
        for i, c in enumerate(self.cards): self.grid.addWidget(c, i // 2, i % 2, Qt.AlignTop)
        self.grid.setColumnStretch(0, 1); self.grid.setColumnStretch(1, 1); self.grid.setRowStretch(len(self.cards) // 2 + 1, 1)
        if not self.cards: self.grid.addWidget(self.empty, 0, 0, 1, 2); self.empty.show()
        if self.view == "week": self.week.refresh()
        self.tick()

    def set_view(self, name):
        self.view = name; self.view_actions["timer"].setChecked(name == "timer"); self.view_actions["week"].setChecked(name == "week")
        timer_view = name == "timer"
        for w in (self.day, self.day_cap, self.plus_btn, self.bot_w): w.setVisible(timer_view)  # day_r follows rounding in tick()
        self.stack.setCurrentIndex(0 if timer_view else 1); self.root.show_scene = timer_view; self.root.update()
        if not timer_view: self.week.refresh()
        self.tick()

    def tick(self):
        a, b = local_day_bounds(QDate.currentDate()); tot = self.ct.totals(a, b); run = self.ct.running()
        per_task = {tid: s for (_, tid), s in tot.items()}
        st = self.ct.get_settings(); rounding = st["rounding_increment"] != "0"
        rh = lambda sec: round_hours(sec, st["rounding_mode"], st["rounding_increment"])
        # [ASSUMPTION] rounding is applied to each task's daily total; cards and the day total sum the rounded tasks
        for c in self.cards:
            rounded = sum(rh(per_task.get(t["id"], 0)) for t in c.co["tasks"]) if rounding else None
            c.update_times(per_task, run["task_id"] if run and run["charge_object_id"] == c.co["id"] else None, rounded)
        self.day.setText(hms(sum(tot.values()))); self.stop_btn.setEnabled(bool(run))
        self.day_r.setText(f"≈ {sum(rh(sec) for sec in per_task.values()):.2f} h rounded" if rounding else ""); self.day_r.setVisible(rounding and self.view == "timer")
        if self.view == "week" and self.ct.running(): self.week.refresh()
        self.setWindowTitle("ChargeTimer" + (" ● running" if run else ""))

    # ---- actions
    def start(self, co_id, task_id):
        try: self.ct.start(co_id, task_id)
        except ValidationError as e: return self.error(e)
        self.tick()

    def stop(self): self.ct.stop(); self.tick()

    def unpin(self, co_id): self.ct.unpin(co_id); self.rebuild()

    def quick_add(self):
        d = QuickAddDialog(self, self.ct)
        if d.exec() and d.chosen: self.ct.pin(d.chosen); self.rebuild()

    def manage(self):
        d = ManageDialog(self, self.ct); d.exec(); self.rebuild()

    def settings_dialog(self):
        d = SettingsDialog(self, self.ct)
        if d.exec():
            d.save(); apply_theme(QApplication.instance(), self.ct.get_settings()["theme"])
            self.apply_decor(); self.menu_btn.setIcon(dots_icon()); self.menu_btn.setStyleSheet(""); self.menu_btn.setStyleSheet("QToolButton::menu-indicator{image:none}")  # re-polish for new palette
            self.rebuild()

    def manage_clients(self):
        ManageClientsDialog(self, self.ct).exec(); self.rebuild()

    def show_widget(self):
        from .widget import WidgetWindow
        if getattr(self, "_widget", None) is None: self._widget = WidgetWindow(self)
        self._widget.reload(); self.hide(); self._widget.show(); self._widget.raise_()

    def manual(self):
        ManualDialog(self, self.ct).exec(); self.tick()

    def add_task(self, co_id):
        d = FieldsDialog(self, "New task", code="", code_label="Task code (4 digits, blank = auto)")
        if d.exec():
            try: self.ct.add_task(co_id, d.name.text().strip(), d.code.text().strip() or None)
            except ValidationError as e: return self.error(e)
            self.rebuild()

    def edit_task(self, co_id, task_id):
        t = self.ct.get_task(co_id, task_id)
        d = FieldsDialog(self, "Edit task", t["name"], t["task_code"], "Task code", t["task_code"] == UNALLOCATED, t["active"])
        if d.exec():
            f = dict(name=d.name.text().strip(), active=d.active.isChecked())
            if t["task_code"] != UNALLOCATED: f["task_code"] = d.code.text().strip()
            try: self.ct.update_task(co_id, task_id, **f)
            except ValidationError as e: return self.error(e)
            self.rebuild()

    def edit_co(self, co_id):
        d = ChargeObjectDialog(self, self.ct, self.ct.get_charge_object(co_id, False))
        if d.exec():
            try: self.ct.update_charge_object(co_id, **d.values())
            except ValidationError as e: return self.error(e)
            self.rebuild()


def main(argv=None):
    path = os.environ.get("CHARGETIMER_DB") or default_db_path()
    if sys.platform.startswith("win"):  # own taskbar identity/icon instead of python's
        try:
            import ctypes; ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ChargeTimer.App")
        except Exception: pass
    app = QApplication(argv or sys.argv); app.setApplicationName("ChargeTimer")
    app.setDesktopFileName("chargetimer")  # Linux: matches chargetimer.desktop so the taskbar shows the icon
    app.setWindowIcon(app_icon())
    ct = ChargeTimer(path); apply_theme(app, ct.get_settings()["theme"])
    w = MainWindow(ct); w.show()
    return app.exec()
