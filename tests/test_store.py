import sys, os, tempfile, unittest
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import jsonschema  # noqa (dev-only, for schema roundtrip test)
from chargetimer import ChargeTimer, ValidationError, round_hours

class Clock:
    def __init__(self): self.t = datetime(2026, 12, 20, 9, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t
    def adv(self, **kw): self.t += timedelta(**kw)

class T(unittest.TestCase):
    def setUp(self):
        self.d = os.path.join(tempfile.mkdtemp(), 'ct.db'); self.c = Clock(); self.ct = ChargeTimer(self.d, self.c)
        self.co = self.ct.add_charge_object("Atlas", code="123")
        self.t1 = self.ct.add_task(self.co["id"], "Answering emails"); self.co = self.ct.get_charge_object(self.co["id"])

    def test_auto_0000_and_numbering(self):
        self.assertEqual([t["task_code"] for t in self.co["tasks"]], ["0000", "0010"])
        self.assertEqual(self.ct.add_task(self.co["id"], "X")["task_code"], "0020")

    def test_same_name_different_tasks_and_duplicate_codes_ok(self):
        co2 = self.ct.add_charge_object("B", code="123")
        t2 = self.ct.add_task(co2["id"], "Answering emails")
        self.assertNotEqual(self.t1["id"], t2["id"])

    def test_duplicate_task_code_rejected(self):
        with self.assertRaises(ValidationError): self.ct.add_task(self.co["id"], "Y", task_code="0010")

    def test_switch_and_totals(self):
        self.ct.start(self.co["id"], self.t1["id"]); self.c.adv(minutes=30)
        self.ct.start(self.co["id"])  # -> 0000
        self.c.adv(minutes=15); self.ct.stop()
        tot = self.ct.day_totals("2026-12-20")
        un = self.co["tasks"][0]["id"]
        self.assertEqual(tot[(self.co["id"], self.t1["id"])], 1800)
        self.assertEqual(tot[(self.co["id"], un)], 900)
        self.assertIsNone(self.ct.running())

    def test_only_one_running_and_noop_restart(self):
        a = self.ct.start(self.co["id"], self.t1["id"]); self.c.adv(minutes=5)
        self.assertEqual(self.ct.start(self.co["id"], self.t1["id"])["id"], a["id"])
        self.assertEqual(len(self.ct.list_entries()), 1)

    def test_inactive_task_rejected(self):
        self.ct.update_task(self.co["id"], self.t1["id"], active=False)
        with self.assertRaises(ValidationError): self.ct.start(self.co["id"], self.t1["id"])

    def test_cannot_deactivate_0000(self):
        with self.assertRaises(ValidationError):
            self.ct.update_task(self.co["id"], self.co["tasks"][0]["id"], active=False)

    def test_edit_rolls_back_on_error_and_persists(self):
        e = self.ct.add_entry(self.co["id"], self.t1["id"], "2026-12-20T10:00:00Z", "2026-12-20T11:00:00Z")
        with self.assertRaises(ValidationError): self.ct.edit_entry(e["id"], end="2026-12-20T09:00:00Z")
        self.assertEqual(self.ct.list_entries()[0]["end"], "2026-12-20T11:00:00Z")
        ct2 = ChargeTimer(self.d, self.c)
        self.assertEqual(len(ct2.list_entries()), 1)
        self.assertEqual(len(ct2.list_charge_objects()), 1)

    def test_totals_clip_to_day(self):
        self.ct.add_entry(self.co["id"], self.t1["id"], "2026-12-19T23:00:00Z", "2026-12-20T01:00:00Z")
        self.assertEqual(sum(self.ct.day_totals("2026-12-20").values()), 3600)

    def test_db_rejects_second_running_entry(self):
        self.ct.start(self.co["id"], self.t1["id"])
        with self.assertRaises(__import__('sqlite3').IntegrityError):
            self.ct.db.execute("INSERT INTO time_entries(id,charge_object_id,task_id,start) VALUES ('x',?,?,'2026-12-20T09:00:00Z')", (self.co["id"], self.t1["id"]))

    def test_export_import_roundtrip_matches_schema(self):
        import json, jsonschema
        doc = self.ct.export_charge_objects()
        jsonschema.validate(doc, json.load(open(os.path.join(os.path.dirname(__file__), "..", "charge_objects.schema.json"))))
        other = ChargeTimer(":memory:", self.c); other.import_charge_objects(doc)
        self.assertEqual(other.export_charge_objects(), doc)


class T2(unittest.TestCase):
    def test_valid_list_board_and_migration(self):
        import sqlite3
        ct = ChargeTimer(":memory:", Clock())
        acme = ct.add_client("Acme"); a = ct.add_charge_object("Zeta", favorite=True, client_id=acme["client_id"])
        b = ct.add_charge_object("Alpha", valid_to="2026-12-01")
        c = ct.add_charge_object("Beta", valid_from="2027-01-01")
        d = ct.add_charge_object("Gamma"); ct.update_charge_object(d["id"], active=False)
        names = [x["name"] for x in ct.list_valid_charge_objects("2026-12-20")]
        self.assertEqual(names, ["Zeta"])
        self.assertEqual([x["name"] for x in ct.list_valid_charge_objects("2026-12-20", "acm")], ["Zeta"])
        ct.pin(a["id"]); ct.pin(a["id"]); self.assertEqual(len(ct.board()), 1)
        ct.unpin(a["id"]); self.assertEqual(ct.board(), [])
        self.assertEqual([c["name"] for c in ct.list_clients()], ["Prime", "Acme"])
        with self.assertRaises(ValidationError): ct.update_charge_object(a["id"], valid_to="soon")

    def test_old_db_migrates(self):
        import sqlite3, tempfile
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        db = sqlite3.connect(path)
        db.executescript("CREATE TABLE charge_objects (id TEXT PRIMARY KEY, name TEXT NOT NULL, code TEXT, description TEXT, active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER);"
                         "INSERT INTO charge_objects VALUES ('x','Old',NULL,NULL,1,1);")
        db.commit(); db.close()
        ct = ChargeTimer(path)
        self.assertEqual(ct.get_charge_object("x", False)["name"], "Old")
        ct.update_charge_object("x", favorite=True); self.assertTrue(ct.get_charge_object("x", False)["favorite"])

    def test_clients(self):
        ct = ChargeTimer(":memory:", Clock())
        self.assertEqual([(c["client_id"], c["name"]) for c in ct.list_clients()], [("0000", "Prime")])
        a, b = ct.add_client("Acme"), ct.add_client("Globex")
        self.assertEqual((a["client_id"], b["client_id"]), ("0001", "0002"))
        ct.update_client("0000", name="MyCo"); self.assertEqual(ct.get_client("0000")["name"], "MyCo")
        with self.assertRaises(ValidationError): ct.update_client("0000", active=False)
        with self.assertRaises(ValidationError): ct.update_client("0001", name="  ")
        self.assertEqual(ct.resolve_client("acme"), "0001"); self.assertEqual(ct.resolve_client(""), "0000")
        c3 = ct.resolve_client("Initech"); self.assertEqual(c3, "0003")
        co = ct.add_charge_object("Proj", client_id="0001")
        self.assertEqual(co["client_name"], "Acme"); ct.update_client("0001", name="Acme Corp")
        self.assertEqual(ct.get_charge_object(co["id"], False)["client_name"], "Acme Corp")
        self.assertEqual(ct.add_charge_object("Own")["client_id"], "0000")
        self.assertEqual([x["name"] for x in ct.list_valid_charge_objects("2026-12-20", "acme corp")], ["Proj"])
        ct.update_client("0001", active=False)
        self.assertEqual([x["name"] for x in ct.list_valid_charge_objects("2026-12-20", "proj")], [])
        with self.assertRaises(ValidationError): ct.add_charge_object("Bad", client_id="0099")

    def test_v4_free_text_client_migrates_and_imports(self):
        import tempfile, sqlite3
        path = os.path.join(tempfile.mkdtemp(), "v4.db"); db = sqlite3.connect(path)
        db.executescript("CREATE TABLE charge_objects (id TEXT PRIMARY KEY, name TEXT NOT NULL, code TEXT, client TEXT, favorite INTEGER NOT NULL DEFAULT 0, valid_from TEXT, valid_to TEXT, description TEXT, active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER);"
                         "INSERT INTO charge_objects(id,name,client) VALUES ('x','A','Acme'),('y','B',NULL);"); db.commit(); db.close()
        ct = ChargeTimer(path)
        self.assertEqual(ct.get_charge_object("x", False)["client_name"], "Acme")
        self.assertEqual(ct.get_charge_object("y", False)["client_name"], "Prime")
        ct2 = ChargeTimer(":memory:")
        doc = {"schema_version": 4, "charge_objects": [{"id": "q", "name": "Q", "client": "Initech", "active": True,
               "tasks": [{"id": "t", "task_code": "0000", "name": "Unallocated", "active": True}]}]}
        ct2.import_charge_objects(doc); self.assertEqual(ct2.get_charge_object("q", False)["client_name"], "Initech")

class T3(unittest.TestCase):
    def test_rounding(self):
        m = 60
        cases = [  # seconds, mode, increment, expected hours
            (25 * m, "standard", "0.5", 0.5), (15 * m, "standard", "0.5", 0.5), (14 * m + 59, "standard", "0.5", 0.0),
            (25 * m, "ceiling", "0.5", 0.5), (31 * m, "ceiling", "0.5", 1.0), (59 * m, "floor", "0.5", 0.5),
            (7 * m, "standard", "0.1", 0.1), (3 * m, "standard", "0.1", 0.1),  # 3 min = exactly half of 6 -> up
            (2 * m + 59, "standard", "0.1", 0.0), (1, "ceiling", "0.1", 0.1), (6 * m, "floor", "0.1", 0.1),
            (8 * m, "standard", "0.25", 0.25), (7 * m + 30, "standard", "0.25", 0.25), (7 * m + 29, "standard", "0.25", 0.0),
            (90 * m, "standard", "1", 2.0), (89 * m, "standard", "1", 1.0), (61 * m, "ceiling", "1", 2.0), (119 * m, "floor", "1", 1.0),
            (0, "ceiling", "0.25", 0.0), (5400, "standard", "0", 1.5),
        ]
        for sec, mode, inc, want in cases:
            self.assertEqual(round_hours(sec, mode, inc), want, (sec, mode, inc))

    def test_settings(self):
        ct = ChargeTimer(":memory:")
        self.assertEqual(ct.get_settings(), {"theme": "light", "rounding_mode": "standard", "rounding_increment": "0", "week_start": "monday"})
        ct.set_setting("theme", "dark"); ct.set_setting("rounding_mode", "ceiling"); ct.set_setting("rounding_increment", "0.25")
        self.assertEqual(ct.rounded_hours(60), 0.25); self.assertEqual(ct.get_settings()["theme"], "dark")
        for t in ("ocean", "midnight", "sunset", "festive"): ct.set_setting("theme", t); self.assertEqual(ct.get_settings()["theme"], t)
        for bad in (("theme", "neon"), ("rounding_increment", "0.3"), ("nope", "x")):
            with self.assertRaises(ValidationError): ct.set_setting(*bad)


class T4(unittest.TestCase):
    def test_week_report_and_csv(self):
        from datetime import date
        ct = ChargeTimer(":memory:", Clock())
        a = ct.add_charge_object("Atlas", "123", client_id=ct.add_client("Acme")["client_id"]); b = ct.add_charge_object("Borealis")
        ta = ct.add_task(a["id"], "Emails")
        d = datetime(2026, 12, 21, 12, 0).astimezone(); u = lambda x: x.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # Monday noon local
        ct.add_entry(a["id"], ta["id"], u(d), u(d + timedelta(minutes=47)))
        ct.add_entry(b["id"], b["tasks"][0]["id"], u(d + timedelta(days=2)), u(d + timedelta(days=2, hours=1)))
        ct.add_entry(a["id"], ta["id"], u(d + timedelta(days=7)), u(d + timedelta(days=7, hours=5)))  # next week: excluded
        self.assertEqual(ct.week_start_date(date(2026, 12, 23)), date(2026, 12, 21))
        r = ct.week_report(date(2026, 12, 23))
        self.assertEqual(r["days"][0], "2026-12-21"); self.assertEqual(len(r["days"]), 7)
        self.assertEqual([x["name"] for x in r["rows"]], ["Atlas", "Borealis"])  # sorted by client name (Acme, Prime), then name
        by = {x["name"]: x for x in r["rows"]}
        self.assertEqual(by["Atlas"]["seconds"][0], 47 * 60); self.assertEqual(by["Borealis"]["seconds"][2], 3600)
        self.assertEqual(r["day_seconds"][0], 47 * 60); self.assertEqual(r["total_seconds"], 47 * 60 + 3600)
        self.assertIn("Day total,,,0.78,0.00,1.00", ct.week_csv(r))  # rounding off: exact hours, 2 decimals
        ct.set_setting("week_start", "sunday")
        self.assertEqual(ct.week_report(date(2026, 12, 23))["days"][0], "2026-12-20")
        ct.set_setting("week_start", "monday"); ct.set_setting("rounding_increment", "0.25"); ct.set_setting("rounding_mode", "ceiling")
        r = ct.week_report(date(2026, 12, 23)); self.assertTrue(r["rounded"])
        self.assertEqual(r["day_hours"][0], 1.0); self.assertEqual(r["total_hours"], 2.0)
        rows = ct.week_csv(r).strip().split("\r\n")
        self.assertEqual(rows[0], "Charge object,Client,Charge code,2026-12-21,2026-12-22,2026-12-23,2026-12-24,2026-12-25,2026-12-26,2026-12-27,Total (hours)")
        self.assertEqual(rows[1], "Day total,,,1.00,0.00,1.00,0.00,0.00,0.00,0.00,2.00")
        self.assertIn("Atlas,Acme,123,1.00,0.00,0.00,0.00,0.00,0.00,0.00,1.00", rows)

if __name__ == "__main__": unittest.main()
