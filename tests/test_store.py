import sqlite3
import tempfile
import unittest
from pathlib import Path

from jobhunt.model import Vacancy
from jobhunt.store import AtsProbe, Store


def v(source_id="1", **kw):
    return Vacancy(source="s", source_id=source_id, url="https://x/" + source_id, title="Senior PHP Engineer", company="Acme", **kw)


NOW = "2026-12-15T09:00:00"


class StoreTest(unittest.TestCase):
    def make(self, path=":memory:"):
        s = Store(path)
        self.addCleanup(s.close)
        return s

    def test_add_returns_id_and_refuses_same_source_id(self):
        s = self.make()
        self.assertIsInstance(s.add(v(), "ready", "", NOW), int)
        self.assertIsNone(s.add(v(), "ready", "", NOW))
        self.assertTrue(s.is_known("s", "1"))
        self.assertFalse(s.is_known("s", "2"))

    def test_dedupe_key_lookup(self):
        s = self.make()
        s.add(v(), "ready", "", NOW)
        self.assertTrue(s.has_dedupe_key("acme|senior php engineer", "2026-12-01"))
        self.assertFalse(s.has_dedupe_key("acme|senior php engineer", "2026-12-16"))
        self.assertFalse(s.has_dedupe_key("", "2026-12-01"))

    def test_dedupe_key_ignores_error_rows(self):
        s = self.make()
        s.add(v(), "error", "", NOW)
        self.assertFalse(s.has_dedupe_key("acme|senior php engineer", "2026-12-01"))

    def test_count_status(self):
        s = self.make()
        s.add(v("1"), "error", "", NOW)
        s.add(v("2"), "error", "", NOW)
        s.add(v("3"), "ready", "", NOW)
        self.assertEqual((s.count_status("error"), s.count_status("ready"), s.count_status("accepted")), (2, 1, 0))

    def test_dedupe_key_ignores_filtered_rows(self):
        s = self.make()
        s.add(v(), "filtered", "wrong stack", NOW)
        self.assertFalse(s.has_dedupe_key("acme|senior php engineer", "2026-12-01"))

    def test_ready_orders_newest_posted_first(self):
        s = self.make()
        s.add(v("1", posted_at="2026-12-01"), "ready", "", NOW)
        s.add(v("2"), "ready", "", NOW)
        s.add(v("3", posted_at="2026-12-10"), "ready", "", NOW)
        self.assertEqual([g.vacancy.source_id for g in s.ready()], ["3", "1", "2"])

    def test_ready_roundtrips_vacancy_fields(self):
        s = self.make()
        s.add(v(description="text", posted_at="2026-12-14"), "ready", "", NOW)
        s.add(v("2"), "filtered", "wrong stack", NOW)
        got = s.ready()
        self.assertEqual([g.vacancy.source_id for g in got], ["1"])
        self.assertEqual(got[0].vacancy.description, "text")
        self.assertEqual(got[0].vacancy, v(description="text", posted_at="2026-12-14"))
        self.assertEqual((got[0].status, got[0].facts, got[0].flags, got[0].decided_at, got[0].first_seen), ("ready", {}, [], "", NOW))

    def test_save_verdict_and_listing(self):
        s = self.make()
        a = s.add(v("1"), "ready", "", NOW)
        b = s.add(v("2"), "ready", "", NOW)
        s.save_verdict(a, "accepted", "", {"fit": 80}, 80, ["salary not stated"], NOW)
        s.save_verdict(b, "rejected", "Russian employer", {"russia": True}, 10, [], NOW)
        self.assertEqual(s.ready(), [])
        acc = s.unexported("accepted")
        self.assertEqual((acc[0].id, acc[0].fit, acc[0].flags, acc[0].facts), (a, 80, ["salary not stated"], {"fit": 80}))
        self.assertEqual(acc[0].decided_at, NOW)
        self.assertEqual(s.unexported("rejected")[0].reason, "Russian employer")

    def test_mark_failed_gives_up_after_three_attempts(self):
        s = self.make()
        a = s.add(v(), "ready", "", NOW)
        s.mark_failed(a)
        s.mark_failed(a)
        self.assertEqual(len(s.ready()), 1)
        s.mark_failed(a)
        self.assertEqual(s.ready(), [])

    def test_reopening_file_keeps_data(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "jobs.db"
            s = Store(path)
            s.add(v(), "ready", "", NOW)
            s.close()
            s2 = Store(path)
            self.addCleanup(s2.close)
            self.assertTrue(s2.is_known("s", "1"))


OLD_SCHEMA = """
CREATE TABLE vacancies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    salary TEXT NOT NULL DEFAULT '',
    employment TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    posted_at TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    facts TEXT NOT NULL DEFAULT '{}',
    fit INTEGER NOT NULL DEFAULT 0,
    flags TEXT NOT NULL DEFAULT '[]',
    attempts INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT '',
    UNIQUE (source, source_id)
);
"""


class ExportedAtTest(unittest.TestCase):
    def make(self, path=":memory:"):
        s = Store(path)
        self.addCleanup(s.close)
        return s

    def decided(self, s, source_id, status, fit=0):
        vid = s.add(v(source_id), "ready", "", NOW)
        s.save_verdict(vid, status, "", {}, fit, [], NOW)
        return vid

    def test_old_database_gains_the_column_and_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            db = sqlite3.connect(str(path))
            db.executescript(OLD_SCHEMA)
            db.execute(
                "INSERT INTO vacancies (source, source_id, url, title, company, status, fit, first_seen) "
                "VALUES ('s', '1', 'https://x/1', 'Old title', 'Acme', 'accepted', 70, ?)", (NOW,))
            db.commit()
            db.close()
            s = Store(path)
            s.close()
            s = Store(path)  # a second opening does not fail
            self.addCleanup(s.close)
            columns = [r[1] for r in s._db.execute("PRAGMA table_info(vacancies)")]
            self.assertIn("exported_at", columns)
            rows = s.unexported("accepted")
            self.assertEqual([(r.vacancy.title, r.fit, r.first_seen) for r in rows], [("Old title", 70, NOW)])
            self.assertEqual(s.last_export(), "")

    def test_unexported_filters_by_status_and_stamp_and_orders_by_fit_then_id(self):
        s = self.make()
        a = self.decided(s, "1", "accepted", 50)
        b = self.decided(s, "2", "accepted", 90)
        c = self.decided(s, "3", "accepted", 50)
        r = self.decided(s, "4", "rejected", 10)
        s.add(v("5"), "ready", "", NOW)
        s.mark_exported([c], "2026-12-15T10:00:00")
        self.assertEqual([g.id for g in s.unexported("accepted")], [b, a])
        self.assertEqual([g.id for g in s.unexported("rejected")], [r])

    def test_exported_in_returns_rows_of_that_stamp_and_status(self):
        s = self.make()
        a = self.decided(s, "1", "accepted", 40)
        b = self.decided(s, "2", "accepted", 80)
        r = self.decided(s, "3", "rejected")
        other = self.decided(s, "4", "accepted")
        s.mark_exported([a, b, r], "2026-12-15T10:00:00")
        s.mark_exported([other], "2026-12-15T12:00:00")
        self.assertEqual([g.id for g in s.exported_in("accepted", "2026-12-15T10:00:00")], [b, a])
        self.assertEqual([g.id for g in s.exported_in("rejected", "2026-12-15T10:00:00")], [r])
        self.assertEqual(s.exported_in("accepted", ""), [])
        self.assertEqual(s.exported_in("accepted", "2026-12-16T00:00:00"), [])

    def test_mark_exported_touches_only_the_given_rows(self):
        s = self.make()
        a = self.decided(s, "1", "accepted")
        b = self.decided(s, "2", "accepted")
        s.mark_exported([a], "2026-12-15T10:00:00")
        self.assertEqual([g.id for g in s.unexported("accepted")], [b])
        s.mark_exported([], "2026-12-15T11:00:00")
        self.assertEqual([g.id for g in s.unexported("accepted")], [b])
        self.assertEqual(s.last_export(), "2026-12-15T10:00:00")

    def test_last_export_is_the_greatest_stamp(self):
        s = self.make()
        self.assertEqual(s.last_export(), "")
        a = self.decided(s, "1", "accepted")
        b = self.decided(s, "2", "rejected")
        s.mark_exported([b], "2026-12-15T12:00:00")
        s.mark_exported([a], "2026-12-15T10:00:00")
        self.assertEqual(s.last_export(), "2026-12-15T12:00:00")


class AtsProbeStoreTest(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.close)

    def add(self, sid, company, status="ready", reason=""):
        self.s.add(Vacancy(source="s", source_id=sid, url="u", title="PHP dev", company=company), status, reason, NOW)

    def test_php_companies_skip_no_php_reasons(self):
        self.add("1", "Acme")
        self.add("2", "Filtered Co", "filtered", "wrong stack")
        self.add("3", "Rejected Co", "rejected", "wrong stack")
        self.add("4", "", "ready")
        self.add("5", "Geo Co", "rejected", "location: Spain only")
        self.add("6", "Acme")
        self.assertEqual(sorted(self.s.companies("php")), ["Acme", "Geo Co"])

    def test_queue_puts_php_first(self):
        for sid, title, posted in (("1", "Go dev", "2026-12-15"), ("2", "PHP dev", "2026-12-01"), ("3", "PHP dev", "2026-12-10")):
            self.s.add(Vacancy(source="s", source_id=sid, url="u", title=title, posted_at=posted), "ready", "", NOW)
        self.assertEqual([v.vacancy.source_id for v in self.s.ready()], ["3", "2", "1"])

    def test_php_companies_skip_other_stacks(self):
        for sid, company, title, reason in (("1", "TS Co", "Full-Stack TypeScript", ""), ("2", "Laravel Co", "Laravel dev", ""),
                                            ("3", "Wrong Co", "PHP dev", "wrong stack")):
            self.s.add(Vacancy(source="s", source_id=sid, url="u", title=title, company=company), "rejected", reason, NOW)
        self.assertEqual(self.s.companies("php"), ["Laravel Co"])

    def test_php_companies_newest_first(self):
        self.add("1", "Old Co")
        self.add("2", "New Co")
        self.assertEqual(self.s.companies("php"), ["New Co", "Old Co"])

    def test_probe_is_saved_and_replaced(self):
        self.s.save_ats_probe(AtsProbe("acme", "Acme", "breezy", "acme", "missing", "2026-11-01"))
        self.s.save_ats_probe(AtsProbe("acme", "Acme", "breezy", "acme", "found", "2026-12-18"))
        self.s.save_ats_probe(AtsProbe("acme", "Acme", "lever", "acme", "unknown", "2026-12-18", 2))
        self.assertEqual(sorted(self.s.ats_probes(), key=lambda p: p.site),
                         [AtsProbe("acme", "Acme", "breezy", "acme", "found", "2026-12-18"),
                          AtsProbe("acme", "Acme", "lever", "acme", "unknown", "2026-12-18", 2)])

    def test_probe_table_is_added_to_an_existing_database(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.sqlite3"
            Store(path).close()
            con = sqlite3.connect(path)
            con.execute("DROP TABLE ats_probes")  # a database made before the table existed
            con.commit()
            con.close()
            s = Store(path)
            self.addCleanup(s.close)
            self.assertEqual(s.ats_probes(), [])
