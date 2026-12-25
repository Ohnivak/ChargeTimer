"""ChargeTimer backend on SQLite (stdlib only).

Rules (Mitch's design): time is charged only to a task; every charge object has an
auto-created task_code '0000' (Unallocated); task_code unique per charge object;
charge `code` optional, mutable, non-unique; only one timer runs at a time.
The database enforces these with constraints; the Python layer adds friendly errors.
"""
import json, os, re, sqlite3, uuid
from datetime import datetime, timezone, timedelta

UNALLOCATED = "0000"

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clients (
  client_id TEXT PRIMARY KEY CHECK (length(client_id) = 4 AND client_id NOT GLOB '*[^0-9]*'),
  name TEXT NOT NULL CHECK (length(name) > 0),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
INSERT OR IGNORE INTO clients(client_id, name, active) VALUES ('0000', 'Prime', 1);  -- the user's own employer
CREATE TABLE IF NOT EXISTS charge_objects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL CHECK (length(name) > 0),
  code TEXT,                               -- optional, mutable, NOT unique
  client_id TEXT NOT NULL DEFAULT '0000',  -- references clients.client_id (checked in Python)
  favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0,1)),
  valid_from TEXT,                         -- 'YYYY-MM-DD' or NULL
  valid_to TEXT,                           -- 'YYYY-MM-DD' or NULL
  description TEXT,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  sort_order INTEGER
);
CREATE TABLE IF NOT EXISTS board (          -- charge objects pinned as cards on the main window
  charge_object_id TEXT PRIMARY KEY REFERENCES charge_objects(id) ON DELETE CASCADE,
  position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  charge_object_id TEXT NOT NULL REFERENCES charge_objects(id) ON DELETE RESTRICT,
  task_code TEXT NOT NULL CHECK (length(task_code) = 4 AND task_code NOT GLOB '*[^0-9]*'),
  name TEXT NOT NULL CHECK (length(name) > 0),   -- not unique
  description TEXT,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  sort_order INTEGER,
  UNIQUE (charge_object_id, task_code),
  UNIQUE (charge_object_id, id)
);
CREATE TABLE IF NOT EXISTS time_entries (
  id TEXT PRIMARY KEY,
  charge_object_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  start TEXT NOT NULL,                     -- UTC 'YYYY-MM-DDTHH:MM:SSZ'
  "end" TEXT,                              -- NULL while running
  note TEXT,
  CHECK ("end" IS NULL OR "end" >= start),
  FOREIGN KEY (charge_object_id, task_id) REFERENCES tasks(charge_object_id, id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running ON time_entries((1)) WHERE "end" IS NULL;
CREATE INDEX IF NOT EXISTS entries_start ON time_entries(start);
INSERT OR IGNORE INTO meta VALUES ('schema_version', '1');
"""
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class ValidationError(ValueError):
    pass


# ---- settings & rounding
SETTING_CHOICES = {
    "theme": ("light", "dark", "ocean", "midnight", "sunset", "festive"),
    "rounding_mode": ("standard", "ceiling", "floor"),
    # increment in hours: "0" = no rounding (exact)  [ASSUMPTION: default is off]
    "rounding_increment": ("0", "1", "0.5", "0.25", "0.1"),
    "week_start": ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"),
}
WEEKDAYS = SETTING_CHOICES["week_start"]  # index == datetime.weekday()
SETTING_DEFAULTS = {"theme": "light", "rounding_mode": "standard", "rounding_increment": "0", "week_start": "monday"}  # [ASSUMPTION] Monday


HOUR_DECIMALS = {"0": 2, "1": 0, "0.5": 1, "0.25": 2, "0.1": 1}  # display precision that matches each rounding increment


def format_hours(hours, increment="0"):
    return f"{hours:.{HOUR_DECIMALS[str(increment)]}f}"


def round_hours(seconds, mode="standard", increment="0"):
    """Seconds -> hours rounded to `increment` hours. Exact arithmetic (no float drift).
    standard = nearest, halves round up; ceiling = always up; floor = always down.
    increment '0' means no rounding: returns the exact fraction of an hour as a float."""
    from fractions import Fraction
    import math
    hours = Fraction(int(seconds), 3600)
    inc = Fraction(str(increment))
    if inc == 0:
        return float(hours)
    units = hours / inc
    n = {"floor": math.floor(units), "ceiling": math.ceil(units),
         "standard": math.floor(units + Fraction(1, 2))}[mode]
    return float(n * inc)


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def fmt(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    try:
        if not TS_RE.match(s): raise ValueError
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        raise ValidationError(f"bad timestamp {s!r}; expected YYYY-MM-DDTHH:MM:SSZ")


def _uid():
    return uuid.uuid4().hex[:12]


class ChargeTimer:
    def __init__(self, path, clock=_now):
        """path: SQLite file, or ':memory:'."""
        self.clock = clock; self._depth = 0
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)  # explicit transactions
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(charge_objects)")}
        for col, ddl in (("favorite", "INTEGER NOT NULL DEFAULT 0"), ("valid_from", "TEXT"), ("valid_to", "TEXT"),
                         ("client_id", "TEXT NOT NULL DEFAULT '0000'")):
            if col not in have:
                self.db.execute(f"ALTER TABLE charge_objects ADD COLUMN {col} {ddl}")
        if "client" in have:  # v4 free-text clients -> client objects (legacy column is left in place, unused)
            for r in self.db.execute("SELECT id, client FROM charge_objects WHERE client IS NOT NULL AND TRIM(client) <> ''").fetchall():
                self.db.execute("UPDATE charge_objects SET client_id=?, client=NULL WHERE id=?", (self.resolve_client(r["client"]), r["id"]))

    def close(self):
        self.db.close()

    class _Tx:
        """Re-entrant: only the outermost block begins/commits."""
        def __init__(self, ct): self.ct = ct
        def __enter__(self):
            if self.ct._depth == 0: self.ct.db.execute("BEGIN IMMEDIATE")
            self.ct._depth += 1
        def __exit__(self, et, *a):
            self.ct._depth -= 1
            if self.ct._depth == 0: self.ct.db.execute("ROLLBACK" if et else "COMMIT")

    def _tx(self):
        return self._Tx(self)

    def _run(self, sql, args=()):
        try:
            return self.db.execute(sql, args)
        except sqlite3.IntegrityError as e:
            raise ValidationError(str(e)) from None

    # ---- row helpers
    @staticmethod
    def _clean(row):
        d = {k: row[k] for k in row.keys() if row[k] is not None}
        for k in ("active", "favorite"):
            if k in d: d[k] = bool(d[k])
        return d

    # ---- lookup
    def get_charge_object(self, co_id, include_tasks=True):
        r = self.db.execute("SELECT * FROM charge_objects WHERE id=?", (co_id,)).fetchone()
        if not r: raise ValidationError(f"unknown charge object {co_id}")
        co = self._clean(r)
        co["client_name"] = self.get_client(co["client_id"])["name"]
        if include_tasks:
            co["tasks"] = [self._clean(t) for t in self.db.execute(
                "SELECT * FROM tasks WHERE charge_object_id=? ORDER BY task_code", (co_id,))]
        return co

    def get_task(self, co_id, task_id):
        r = self.db.execute("SELECT * FROM tasks WHERE charge_object_id=? AND id=?", (co_id, task_id)).fetchone()
        if not r: raise ValidationError(f"unknown task {task_id} in charge object {co_id}")
        return self._clean(r)

    def list_charge_objects(self, include_inactive=False):
        q = "SELECT id FROM charge_objects" + ("" if include_inactive else " WHERE active=1") + " ORDER BY sort_order, name"
        return [self.get_charge_object(r["id"]) for r in self.db.execute(q).fetchall()]

    def list_valid_charge_objects(self, on_date, query=""):
        """Active charge objects whose valid window includes on_date ('YYYY-MM-DD'); favorites first, then by name.
        query: case-insensitive substring of name, client or code."""
        q = query.strip().lower(); out = []
        for co in self.list_charge_objects():
            if co.get("valid_from") and on_date < co["valid_from"]: continue
            if co.get("valid_to") and on_date > co["valid_to"]: continue
            if not self.get_client(co["client_id"])["active"]: continue  # [ASSUMPTION] disabled client hides its codes
            if q and q not in " ".join(co.get(k, "") for k in ("name", "client_name", "code")).lower(): continue
            out.append(co)
        out.sort(key=lambda c: (not c.get("favorite", False), c["name"].lower()))
        return out

    # ---- settings
    def get_settings(self):
        out = dict(SETTING_DEFAULTS)
        for r in self.db.execute("SELECT key, value FROM settings"):
            if r["key"] in SETTING_CHOICES and r["value"] in SETTING_CHOICES[r["key"]]: out[r["key"]] = r["value"]
        return out

    def set_setting(self, key, value):
        if key not in SETTING_CHOICES or str(value) not in SETTING_CHOICES[key]:
            raise ValidationError(f"invalid setting {key}={value!r}")
        self._run("INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def rounded_hours(self, seconds):
        s_ = self.get_settings(); return round_hours(seconds, s_["rounding_mode"], s_["rounding_increment"])

    # ---- clients (client_id '0000' = Prime, the user's own employer; others numbered 0001, 0002, ...)
    def get_client(self, client_id):
        r = self.db.execute("SELECT * FROM clients WHERE client_id=?", (client_id,)).fetchone()
        if not r: raise ValidationError(f"unknown client {client_id}")
        return self._clean(r)

    def list_clients(self, include_inactive=False):
        q = "SELECT client_id FROM clients" + ("" if include_inactive else " WHERE active=1") + " ORDER BY client_id"
        return [self.get_client(r[0]) for r in self.db.execute(q).fetchall()]

    def add_client(self, name):
        name = (name or "").strip()
        if not name: raise ValidationError("client name is required")
        with self._tx():
            n = max(int(r[0]) for r in self.db.execute("SELECT client_id FROM clients")) + 1
            if n > 9999: raise ValidationError("client ids exhausted")
            self._run("INSERT INTO clients(client_id,name,active) VALUES (?,?,1)", (f"{n:04d}", name))
        return self.get_client(f"{n:04d}")

    def update_client(self, client_id, **fields):
        self.get_client(client_id)
        for k in fields:
            if k not in ("name", "active"): raise ValidationError(f"cannot update field {k}")
        if "name" in fields and not fields["name"].strip(): raise ValidationError("client name is required")
        if client_id == "0000" and fields.get("active") is False: raise ValidationError("client 0000 cannot be disabled")
        if "name" in fields: fields["name"] = fields["name"].strip()
        self._update("clients", client_id, fields, key="client_id")
        return self.get_client(client_id)

    def resolve_client(self, name):
        """client_id for a typed name: blank -> 0000; existing name (case-insensitive) -> its id; else a new client."""
        name = (name or "").strip()
        if not name: return "0000"
        r = self.db.execute("SELECT client_id FROM clients WHERE lower(name)=lower(?)", (name,)).fetchone()
        return r[0] if r else self.add_client(name)["client_id"]

    # ---- board (cards on the main window)
    def board(self):
        ids = [r[0] for r in self.db.execute("SELECT charge_object_id FROM board ORDER BY position")]
        return [self.get_charge_object(i) for i in ids]

    def pin(self, co_id):
        self.get_charge_object(co_id, False)
        n = self.db.execute("SELECT COALESCE(MAX(position),0)+1 FROM board").fetchone()[0]
        self.db.execute("INSERT OR IGNORE INTO board(charge_object_id, position) VALUES (?,?)", (co_id, n))

    def unpin(self, co_id):
        self.db.execute("DELETE FROM board WHERE charge_object_id=?", (co_id,))

    # ---- charge objects & tasks
    def add_charge_object(self, name, code=None, description=None, client_id="0000", favorite=False,
                          valid_from=None, valid_to=None):
        co_id = _uid()
        with self._tx():
            n = self.db.execute("SELECT COUNT(*) FROM charge_objects").fetchone()[0]
            self.get_client(client_id)
            for d in (valid_from, valid_to):
                if d: datetime.strptime(d, "%Y-%m-%d")
            self._run("INSERT INTO charge_objects(id,name,code,description,client_id,favorite,valid_from,valid_to,active,sort_order)"
                      " VALUES (?,?,?,?,?,?,?,?,1,?)",
                      (co_id, name, code, description, client_id, int(favorite), valid_from, valid_to, n + 1))
            self._run("INSERT INTO tasks(id,charge_object_id,task_code,name,active) VALUES (?,?,?,?,1)",
                      (_uid(), co_id, UNALLOCATED, "Unallocated"))
        return self.get_charge_object(co_id)

    def update_charge_object(self, co_id, **fields):
        self.get_charge_object(co_id, False)
        for k in fields:
            if k not in ("name", "code", "description", "active", "sort_order", "client_id", "favorite", "valid_from", "valid_to"):
                raise ValidationError(f"cannot update field {k}")
            if k in ("valid_from", "valid_to") and fields[k]:
                try: datetime.strptime(fields[k], "%Y-%m-%d")
                except ValueError: raise ValidationError(f"{k} must be YYYY-MM-DD") from None
        if "client_id" in fields: self.get_client(fields["client_id"])
        self._update("charge_objects", co_id, fields)
        return self.get_charge_object(co_id)

    def add_task(self, co_id, name, task_code=None, description=None):
        self.get_charge_object(co_id, False)
        with self._tx():
            if task_code is None:  # [ASSUMPTION] auto-number in steps of 10 from 0010
                used = {r[0] for r in self.db.execute("SELECT task_code FROM tasks WHERE charge_object_id=?", (co_id,))}
                n = 10
                while f"{n:04d}" in used: n += 10
                task_code = f"{n:04d}"
            t_id = _uid()
            self._run("INSERT INTO tasks(id,charge_object_id,task_code,name,description,active) VALUES (?,?,?,?,?,1)",
                      (t_id, co_id, task_code, name, description))
        return self.get_task(co_id, t_id)

    def update_task(self, co_id, task_id, **fields):
        t = self.get_task(co_id, task_id)
        for k in fields:
            if k not in ("name", "description", "active", "sort_order", "task_code"):
                raise ValidationError(f"cannot update field {k}")
        if t["task_code"] == UNALLOCATED and (fields.get("active") is False or ("task_code" in fields and fields["task_code"] != UNALLOCATED)):
            raise ValidationError("the 0000 Unallocated task cannot be deactivated or renumbered")
        if fields.get("task_code") == UNALLOCATED and t["task_code"] != UNALLOCATED:
            raise ValidationError("task_code 0000 is reserved for Unallocated")
        self._update("tasks", task_id, fields)
        return self.get_task(co_id, task_id)

    def _update(self, table, row_id, fields, key="id"):
        if not fields: return
        vals = [int(v) if k in ("active", "favorite") else v for k, v in fields.items()]
        sets = ", ".join(f"{k}=?" for k in fields)
        self._run(f"UPDATE {table} SET {sets} WHERE {key}=?", (*vals, row_id))

    # ---- time entries
    def _entry(self, entry_id):
        r = self.db.execute("SELECT * FROM time_entries WHERE id=?", (entry_id,)).fetchone()
        if not r: raise ValidationError(f"unknown entry {entry_id}")
        d = dict(r)
        return {k: v for k, v in d.items() if v is not None or k == "end"}

    def list_entries(self, since=None, until=None):
        """Entries overlapping [since, until), oldest first. Datetimes, UTC."""
        q, a = "SELECT id FROM time_entries WHERE 1=1", []
        if until: q += " AND start < ?"; a.append(fmt(until))
        if since: q += ' AND ("end" IS NULL OR "end" > ?)'; a.append(fmt(since))
        return [self._entry(r["id"]) for r in self.db.execute(q + " ORDER BY start", a)]

    def running(self):
        r = self.db.execute('SELECT id FROM time_entries WHERE "end" IS NULL').fetchone()
        return self._entry(r["id"]) if r else None

    def start(self, co_id, task_id=None, note=None):
        """Start (or switch to) a task, stopping any running entry at the same instant.
        [ASSUMPTION] task_id omitted -> the charge object's 0000 Unallocated task.
        Starting the already-running task is a no-op."""
        co = self.get_charge_object(co_id)
        if task_id is None:
            task_id = next(t["id"] for t in co["tasks"] if t["task_code"] == UNALLOCATED)
        task = self.get_task(co_id, task_id)
        if not co["active"] or not task["active"]:
            raise ValidationError("cannot charge time to an inactive charge object or task")
        with self._tx():
            cur = self.running()
            if cur and cur["charge_object_id"] == co_id and cur["task_id"] == task_id:
                return cur
            now = fmt(self.clock())
            if cur:
                self._run('UPDATE time_entries SET "end"=? WHERE id=?', (now, cur["id"]))
            e_id = _uid()
            self._run("INSERT INTO time_entries(id,charge_object_id,task_id,start,note) VALUES (?,?,?,?,?)",
                      (e_id, co_id, task_id, now, note))
        return self._entry(e_id)

    switch = start

    def stop(self):
        with self._tx():
            cur = self.running()
            if not cur: return None
            self._run('UPDATE time_entries SET "end"=? WHERE id=?', (fmt(self.clock()), cur["id"]))
        return self._entry(cur["id"])

    def add_entry(self, co_id, task_id, start, end, note=None):
        """Manual entry. [ASSUMPTION] overlaps allowed."""
        parse(start); parse(end)
        e_id = _uid()
        self._run('INSERT INTO time_entries(id,charge_object_id,task_id,start,"end",note) VALUES (?,?,?,?,?,?)',
                  (e_id, co_id, task_id, start, end, note))
        return self._entry(e_id)

    def edit_entry(self, entry_id, **fields):
        self._entry(entry_id)
        for k, v in fields.items():
            if k not in ("charge_object_id", "task_id", "start", "end", "note"):
                raise ValidationError(f"cannot edit field {k}")
            if k in ("start", "end") and v is not None: parse(v)
        if fields:
            sets = ", ".join(f'"{k}"=?' for k in fields)
            self._run(f"UPDATE time_entries SET {sets} WHERE id=?", (*fields.values(), entry_id))
        return self._entry(entry_id)

    def delete_entry(self, entry_id):
        self._entry(entry_id)
        self._run("DELETE FROM time_entries WHERE id=?", (entry_id,))

    # ---- reporting
    def totals(self, since=None, until=None):
        """Seconds per (charge_object_id, task_id), entries clipped to [since, until). Running entry counts to now."""
        now = self.clock(); out = {}
        for e in self.list_entries(since, until):
            s = parse(e["start"]); en = parse(e["end"]) if e["end"] else now
            if since and s < since: s = since
            if until and en > until: en = until
            if en > s:
                k = (e["charge_object_id"], e["task_id"])
                out[k] = out.get(k, 0) + int((en - s).total_seconds())
        return out

    def day_totals(self, day):
        """day 'YYYY-MM-DD'. [ASSUMPTION] UTC days until the UI knows the user's time zone."""
        d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return self.totals(d, d + timedelta(days=1))

    # ---- week view
    def week_start_date(self, any_day):
        """First day of the work week containing any_day (a date), per the week_start setting."""
        start = WEEKDAYS.index(self.get_settings()["week_start"])
        return any_day - timedelta(days=(any_day.weekday() - start) % 7)

    def week_report(self, any_day):
        """Totals for the 7 local days of the work week containing any_day (a datetime.date).

        Rounding (settings) is applied per task per day; cells, the day-total row and the row totals add the rounded
        tasks, so every number in the table agrees with its row and column. Rows = charge objects that have time that
        week or are pinned on the board."""
        s_ = self.get_settings(); first = self.week_start_date(any_day)
        days = [first + timedelta(days=i) for i in range(7)]
        per_day = []  # [{(co_id, task_id): seconds}]
        for d in days:
            a = datetime(d.year, d.month, d.day).astimezone()          # local midnight (DST-safe)
            n = d + timedelta(days=1); b = datetime(n.year, n.month, n.day).astimezone()
            per_day.append(self.totals(a.astimezone(timezone.utc), b.astimezone(timezone.utc)))
        co_ids = {co for day in per_day for (co, _) in day} | {c["id"] for c in self.board()}
        rows = []
        for co_id in co_ids:
            co = self.get_charge_object(co_id, False)
            secs = [sum(v for (c, _), v in day.items() if c == co_id) for day in per_day]
            hrs = [sum(round_hours(v, s_["rounding_mode"], s_["rounding_increment"]) for (c, _), v in day.items() if c == co_id) for day in per_day]
            rows.append({"charge_object_id": co_id, "name": co["name"], "client_name": co["client_name"], "code": co.get("code", ""),
                         "seconds": secs, "hours": hrs, "total_seconds": sum(secs), "total_hours": sum(hrs)})
        rows.sort(key=lambda r: (r["client_name"].lower(), r["name"].lower()))
        day_s = [sum(r["seconds"][i] for r in rows) for i in range(7)]
        day_h = [sum(r["hours"][i] for r in rows) for i in range(7)]
        return {"days": [d.isoformat() for d in days], "rows": rows, "day_seconds": day_s, "day_hours": day_h,
                "total_seconds": sum(day_s), "total_hours": sum(day_h), "rounded": s_["rounding_increment"] != "0", "increment": s_["rounding_increment"],
                "rounding": f'{s_["rounding_mode"]} to {s_["rounding_increment"]} h' if s_["rounding_increment"] != "0" else "none"}

    @staticmethod
    def week_csv(rep):
        """CSV text of a week_report. Values are decimal hours, rounded and formatted per the rounding settings.
        First data row is the day totals; last column is the code total."""
        import csv, io
        out = io.StringIO(); w = csv.writer(out, lineterminator="\r\n"); f = lambda h: format_hours(h, rep["increment"])
        w.writerow(["Charge object", "Client", "Charge code", *rep["days"], "Total (hours)"])
        w.writerow(["Day total", "", "", *[f(h) for h in rep["day_hours"]], f(rep["total_hours"])])
        for r in rep["rows"]:
            w.writerow([r["name"], r["client_name"], r["code"], *[f(h) for h in r["hours"]], f(r["total_hours"])])
        return out.getvalue()

    # ---- JSON import/export (charge_objects.schema.json v3 shape)
    def export_charge_objects(self):
        cos = self.list_charge_objects(include_inactive=True)
        for co in cos:
            co.pop("client_name")
            for t in co["tasks"]: t.pop("charge_object_id")
        return {"schema_version": 5, "clients": self.list_clients(include_inactive=True), "charge_objects": cos}

    def import_charge_objects(self, doc):
        """Insert charge objects/tasks from a v3 or v4 document; ids already present are skipped. Returns count added."""
        added = 0
        if doc.get("schema_version") not in (3, 4, 5): raise ValidationError("expected schema_version 3, 4 or 5")
        if not isinstance(doc.get("charge_objects"), list): raise ValidationError("charge_objects must be a list")
        with self._tx():
            remap = {}  # v5 file client_id -> local client_id (ids are local; match by name)
            for c in doc.get("clients", []):
                remap[c["client_id"]] = "0000" if c["client_id"] == "0000" else self.resolve_client(c["name"])
                if c["client_id"] != "0000" and not c.get("active", True): self.db.execute("UPDATE clients SET active=0 WHERE client_id=?", (remap[c["client_id"]],))
            for co in doc["charge_objects"]:
                if self.db.execute("SELECT 1 FROM charge_objects WHERE id=?", (co["id"],)).fetchone(): continue
                self._run("INSERT INTO charge_objects(id,name,code,description,client_id,favorite,valid_from,valid_to,active,sort_order)"
                          " VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (co["id"], co["name"], co.get("code"), co.get("description"),
                           remap.get(co.get("client_id"), "0000") if "client_id" in co else self.resolve_client(co.get("client")),
                           int(co.get("favorite", False)), co.get("valid_from"), co.get("valid_to"),
                           int(co["active"]), co.get("sort_order")))
                if UNALLOCATED not in {t["task_code"] for t in co["tasks"]}:
                    raise ValidationError(f"charge object {co['id']} lacks the 0000 task")
                for t in co["tasks"]:
                    self._run("INSERT INTO tasks(id,charge_object_id,task_code,name,description,active,sort_order) VALUES (?,?,?,?,?,?,?)",
                              (t["id"], co["id"], t["task_code"], t["name"], t.get("description"), int(t["active"]), t.get("sort_order")))
                added += 1
        return added
