import datetime
import fcntl
import io
import re
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from jobhunt import pipeline
from jobhunt.assess import AssessError
from jobhunt.config import load
from jobhunt.model import Vacancy
from jobhunt.sources import himalayas, larajobs
from jobhunt.store import Store
from tests.fakes import FakeHttp
from tests.test_profile import document, para
from tests.test_rules import GOOD

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.datetime(2026, 12, 15, 9, 0, 0)
STAMP = "2026-12-15T09:00:00"


def php(i, **kw):
    f = dict(source="a", source_id=str(i), url=f"https://x/{i}", title="Senior PHP Engineer", company=f"Co{i}",
             description="We use PHP and Laravel.", posted_at="2026-12-14")
    f.update(kw)
    return Vacancy(**f)


def nophp(i, **kw):
    f = dict(title="Java Developer", description="Spring only.")
    f.update(kw)
    return php(i, **f)


def src(*vacancies):
    def fetch(ctx):
        yield from vacancies
    return fetch


def boom(ctx):
    raise RuntimeError("it\nbroke\x07 " + "x" * 300)
    yield  # pragma: no cover


def good_facts(**kw):
    return {**GOOD, "fit": 80, **kw}


def runner_with(facts_for=lambda vid: good_facts(), calls=None):
    def runner(prompt, cfg):
        if calls is not None:
            calls.append(prompt)
        ids = re.findall(r'<vacancy id="(\d+)"', prompt)
        return {"results": [{"id": i, **facts_for(int(i))} for i in ids]}
    return runner


good_runner = runner_with()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cv = self.dir / "cv.docx"
        self.write_cv(self.cv)
        self.store = Store(self.dir / "var" / "jobhunt.sqlite3")
        self.addCleanup(self.store.close)

    def write_cv(self, path):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/document.xml", document(para("Senior PHP developer")))

    def cfg_with(self, names=("a",), **kw):
        base = load(ROOT / "config.example.toml")
        fields = dict(
            root=self.dir, db_path=self.dir / "var" / "jobhunt.sqlite3", out_dir=self.dir / "out",
            llm_cwd=self.dir / "var" / "llm", lock_path=self.dir / "var" / "run.lock", cv_path=self.cv,
            llm_batch_size=2, llm_parallel=1, sources=tuple(names))
        return replace(base, **{**fields, **kw})

    def run_pipeline(self, sources, runner=good_runner, names=None, cfg=None, **kw):
        cfg = cfg or self.cfg_with(names or tuple(sources))
        self.cfg = cfg
        return pipeline.run(cfg, self.store, FakeHttp({}), runner=runner, now=NOW, sources=sources, **kw)

    def html(self):
        return (self.cfg.out_dir / "vacancies.html").read_text(encoding="utf-8")

    def status_of(self, source_id):
        row = self.store._db.execute("SELECT status, attempts FROM vacancies WHERE source_id = ?", (source_id,)).fetchone()
        return row["status"], row["attempts"]


class RunTest(Base):
    def test_run_end_to_end(self):
        s = self.run_pipeline({"a": src(php("1"), php("2"), nophp("3"))})
        self.assertEqual((s.fetched, s.added, s.filtered, s.assessed, s.accepted, s.exported), ({"a": 3}, 3, 1, 2, 2, 2))
        self.assertEqual((s.rejected, s.failed, s.queued, s.errors), (0, 0, 0, {}))
        self.assertIn("Senior PHP Engineer", self.html())
        self.assertEqual(sorted(p.name for p in self.cfg.out_dir.iterdir()), ["archive", "vacancies.html"])

    def test_stamps_use_the_run_time(self):
        self.run_pipeline({"a": src(php("1"))})
        row = self.store._db.execute("SELECT first_seen, decided_at FROM vacancies").fetchone()
        self.assertEqual((row["first_seen"], row["decided_at"]), (STAMP, STAMP))

    def test_second_run_adds_nothing_and_calls_model_zero_times(self):
        sources = {"a": src(php("1"), php("2"))}
        self.run_pipeline(sources)
        calls = []
        s = self.run_pipeline(sources, runner=runner_with(calls=calls))
        self.assertEqual((s.added, s.assessed, len(calls), s.exported), (0, 0, 0, 0))
        self.assertIn("Senior PHP Engineer", self.html())  # the first batch stays on the page

    def test_a_run_that_accepts_nothing_leaves_the_batch_and_reports_zero(self):
        first = self.run_pipeline({"a": src(php("1"), php("2"))})
        self.assertEqual((first.accepted, first.exported), (2, 2))
        second = self.run_pipeline({"a": src(nophp("3"))})
        self.assertEqual((second.accepted, second.exported), (0, 0))
        self.assertIn("Senior PHP Engineer", self.html())
        self.assertEqual(len(list((self.cfg.out_dir / "archive").glob("*.html"))), 1)

    def test_run_passes_the_run_time_problems_and_queue_to_export(self):
        with mock.patch.object(pipeline.export, "export", return_value=5) as fake:
            s = self.run_pipeline({"bad": boom, "a": src(php("1"))}, runner=failing_on(1))
        args, kwargs = fake.call_args
        self.assertEqual(args[:3], (self.store, self.cfg, NOW))
        self.assertEqual(s.exported, 5)
        self.assertTrue(any("bad:" in line for line in args[3]))
        self.assertEqual(args[4], s.queued)

    def test_failing_source_is_reported_and_others_continue(self):
        def partial(ctx):
            yield php("9")
            raise ValueError("half way")
        sources = {"bad": boom, "partial": partial, "a": src(php("1"))}
        s = self.run_pipeline(sources)
        self.assertEqual(set(s.errors), {"bad", "partial"})
        self.assertEqual((s.accepted, s.fetched["partial"], s.fetched["a"]), (2, 1, 1))
        self.assertEqual(s.errors["partial"], "ValueError: half way")

    def test_error_text_is_one_short_line_without_control_characters(self):
        s = self.run_pipeline({"bad": boom})
        msg = s.errors["bad"]
        self.assertLessEqual(len(msg), 200)
        self.assertTrue(msg.startswith("RuntimeError: it broke "))
        self.assertIsNone(re.search(r"[\x00-\x1f\x7f]", msg))

    def test_unknown_source_name_is_an_error_not_a_crash(self):
        s = self.run_pipeline({"a": src(php("1"))}, names=("nope", "a"))
        self.assertIn("nope", s.errors)
        self.assertEqual(s.accepted, 1)

    def test_same_vacancy_from_two_sources_is_assessed_once(self):
        sources = {"a": src(php("1", company="Same")), "b": src(php("1", source="b", company="Same"))}
        s = self.run_pipeline(sources)
        self.assertEqual((s.duplicates, s.assessed, s.added), (1, 1, 2))

    def test_sources_are_downloaded_side_by_side_and_stored_in_the_order_of_the_config(self):
        b_asked = threading.Event()

        def slow(ctx):
            self.assertTrue(b_asked.wait(5))  # answers only once the other source has been asked
            yield php("1", company="Same")

        def quick(ctx):
            b_asked.set()
            yield php("1", source="b", company="Same")
        s = self.run_pipeline({"a": slow, "b": quick})
        self.assertEqual((s.errors, s.duplicates, s.accepted), ({}, 1, 1))
        rows = {r["source"]: r["status"] for r in self.store._db.execute("SELECT source, status FROM vacancies")}
        self.assertEqual(rows, {"a": "accepted", "b": "duplicate"})

    def test_a_posting_is_known_once_stored_or_yielded_by_the_same_source(self):
        self.store.add(php("1"), "ready", "", STAMP)
        seen = []

        def fetch(ctx):
            seen.append((ctx.is_known("a", "1"), ctx.is_known("a", "2")))
            yield php("2")
            seen.append(ctx.is_known("a", "2"))
        self.run_pipeline({"a": fetch})
        self.assertEqual(seen, [(True, False), True])

    def test_hiring_sites_run_after_the_other_sources_are_stored(self):
        seen = []

        def ats(ctx):
            seen.extend(ctx.store.php_companies())
            yield from ()
        s = self.run_pipeline({"ats": ats, "a": src(php("1"))})
        self.assertEqual((seen, s.errors), (["Co1"], {}))

    def test_postings_without_id_or_title_are_ignored(self):
        s = self.run_pipeline({"a": src(php(""), php("2", title=""), php("3"))})
        self.assertEqual((s.fetched["a"], s.added), (3, 1))

    def test_a_posting_that_breaks_the_filter_does_not_stop_the_source(self):
        s = self.run_pipeline({"a": src(php("1", description=None), php("2"))})
        self.assertEqual(s.accepted, 1)

    def test_rejected_by_rules_waits_for_a_batch_with_an_accepted_posting(self):
        s = self.run_pipeline({"a": src(php("1"))}, runner=runner_with(lambda vid: good_facts(php_role=False)))
        self.assertEqual((s.accepted, s.rejected, s.exported, s.assessed), (0, 1, 0, 1))
        self.assertNotIn("Отсеяно после проверки", self.html())
        s = self.run_pipeline({"a": src(php("1"), php("2"))})
        self.assertEqual(s.exported, 1)
        self.assertIn("Отсеяно после проверки: 1", self.html())

    def test_batch_is_retried_once(self):
        calls = []
        def flaky(prompt, cfg):
            calls.append(1)
            if len(calls) == 1:
                raise AssessError("hiccup")
            return good_runner(prompt, cfg)
        s = self.run_pipeline({"a": src(php("1"))}, runner=flaky)
        self.assertEqual((s.accepted, len(calls), s.errors), (1, 2, {}))

    def test_vacancy_missing_from_answer_is_marked_failed(self):
        def partial(prompt, cfg):
            ids = re.findall(r'<vacancy id="(\d+)"', prompt)
            return {"results": [{"id": ids[0], **good_facts()}]}
        s = self.run_pipeline({"a": src(php("1"), php("2"))}, runner=partial)
        self.assertEqual((s.accepted, s.failed, s.queued), (1, 1, 1))

    def test_run_stops_after_max_batches(self):
        sources = {"a": src(*(php(str(i)) for i in range(1, 6)))}
        calls = []
        s = self.run_pipeline(sources, runner=runner_with(calls=calls), max_batches=1)
        self.assertEqual((s.assessed, s.queued, len(calls)), (2, 3, 1))
        s = self.run_pipeline(sources, runner=runner_with(calls=calls), max_batches=1)
        self.assertEqual((s.assessed, s.queued, len(calls)), (2, 1, 2))
        self.assertEqual(self.store.count_status("accepted"), 4)

    def test_default_batch_limit_comes_from_config(self):
        sources = {"a": src(*(php(str(i)) for i in range(1, 6)))}
        s = self.run_pipeline(sources, cfg=self.cfg_with(("a",), llm_max_batches=2))
        self.assertEqual((s.assessed, s.queued), (4, 1))

    def test_max_batches_zero_means_no_limit(self):
        sources = {"a": src(*(php(str(i)) for i in range(1, 6)))}
        s = self.run_pipeline(sources, max_batches=0)
        self.assertEqual((s.assessed, s.queued), (5, 0))

    def test_fit_is_clamped_and_converted_to_int(self):
        facts = {1: good_facts(fit=250), 2: good_facts(fit=-5), 3: good_facts(fit=71.9)}
        self.run_pipeline({"a": src(php("1"), php("2"), php("3"))}, runner=runner_with(lambda vid: facts[vid]))
        fits = sorted(r["fit"] for r in self.store._db.execute("SELECT fit FROM vacancies"))
        self.assertEqual(fits, [0, 71, 100])

    def test_non_numeric_fit_fails_only_that_posting(self):
        for bad in ("high", True, None, float("nan")):
            with self.subTest(bad=bad):
                self.setUp()
                facts = {1: good_facts(fit=bad), 2: good_facts()}
                s = self.run_pipeline({"a": src(php("1"), php("2"))}, runner=runner_with(lambda vid: facts[vid]))
                self.assertEqual((s.failed, s.accepted), (1, 1))

    def test_europe_penalty_and_fit_threshold_come_from_the_config(self):
        facts = {1: good_facts(fit=70, europe_only=True), 2: good_facts(fit=55, europe_only=True),
                 3: good_facts(fit=39), 4: good_facts(fit=40)}
        s = self.run_pipeline({"a": src(*(php(str(i)) for i in range(1, 5)))}, runner=runner_with(lambda vid: facts[vid]))
        self.assertEqual((self.cfg.min_fit, self.cfg.europe_penalty), (40, 20))
        self.assertEqual((s.accepted, s.rejected, s.exported), (2, 2, 2))
        rows = {r["source_id"]: (r["status"], r["fit"], r["reason"], r["flags"])
                for r in self.store._db.execute("SELECT source_id, status, fit, reason, flags FROM vacancies")}
        self.assertEqual(rows["1"][:3], ("accepted", 50, ""))
        self.assertIn("только Европа: −20", rows["1"][3])
        self.assertEqual(rows["2"][:3], ("rejected", 35, "оценка 35 ниже 40 (только Европа: −20)"))
        self.assertEqual(rows["3"][:3], ("rejected", 39, "оценка 39 ниже 40"))
        self.assertEqual(rows["4"][:3], ("accepted", 40, ""))
        page = self.html()
        self.assertIn('<td class="fit">50</td>', page)
        self.assertNotIn('<td class="fit">35</td>', page)
        self.assertIn("оценка 39 ниже 40", page.split("<details>")[1])

    def test_facts_that_break_the_rules_fail_only_that_posting(self):
        facts = {1: good_facts(employment=5), 2: good_facts()}
        s = self.run_pipeline({"a": src(php("1"), php("2"))}, runner=runner_with(lambda vid: facts[vid]))
        self.assertEqual((s.failed, s.accepted, s.queued), (1, 1, 1))
        self.assertEqual(self.status_of("1"), ("ready", 1))


def posts(n):
    """n postings, Co1 the newest: with a batch size of 2 they go to the model in this order."""
    return [php(str(i), company=f"Co{i}", posted_at=f"2026-12-{15 - i:02d}") for i in range(1, n + 1)]


def failing_on(*companies, calls=None, how="raise"):
    """A runner that fails for every prompt that names one of the companies."""
    def runner(prompt, cfg):
        if calls is not None:
            calls.append(prompt)
        if any(f"Co{c}" in prompt for c in companies):
            if how == "raise":
                raise AssessError("usage limit")
            return {"results": [{"id": "99999", **good_facts()}]}
        return good_runner(prompt, cfg)
    return runner


class DropRulesTest(Base):
    OFFICE = dict(location="Berlin (hybrid)")

    def test_rules_drop_nothing_by_default(self):
        calls = []
        s = self.run_pipeline({"a": src(php("1", **self.OFFICE))}, runner=runner_with(calls=calls))
        self.assertEqual((self.cfg.drop_rules, s.dropped, len(calls), s.accepted), ((), 0, 1, 1))

    def test_a_switched_on_rule_drops_before_the_model_and_the_page_shows_it(self):
        calls = []
        cfg = self.cfg_with(("a",), drop_rules=("office_label",))
        s = self.run_pipeline({"a": src(php("1", **self.OFFICE), php("2"))}, runner=runner_with(calls=calls), cfg=cfg)
        self.assertEqual((s.dropped, s.assessed, s.accepted, len(calls), s.errors), (1, 1, 1, 1, {}))
        self.assertNotIn("Co1", calls[0])
        self.assertIn("правило office_label: не удалёнка", self.html())
        self.assertIn("Отсеяно правилами до модели: 1", pipeline.format_summary(s, cfg))
        self.assertEqual([v.vacancy.source_id for v in self.store.judged()], ["2"])  # no verdict of the model

    def test_an_unknown_rule_is_reported_and_drops_nothing(self):
        cfg = self.cfg_with(("a",), drop_rules=("typo",))
        s = self.run_pipeline({"a": src(php("1"))}, cfg=cfg)
        self.assertEqual((s.dropped, s.accepted), (0, 1))
        self.assertIn("typo", s.errors["rules"])
        self.assertIn("typo", self.html())


class ModelPhaseFailureTest(Base):
    def attempts(self, *ids):
        return [self.status_of(str(i)) for i in ids]

    def test_model_outage_burns_nothing_and_still_exports(self):
        calls = []
        down = failing_on(*range(1, 7), calls=calls)
        s = self.run_pipeline({"a": src(*posts(6))}, runner=down)
        self.assertEqual((s.failed, s.accepted, len(calls), s.queued), (0, 0, 4, 6))
        self.assertIn("usage limit", s.errors["model"])
        self.assertEqual(self.attempts(*range(1, 7)), [("ready", 0)] * 6)
        self.assertTrue((self.cfg.out_dir / "vacancies.html").exists())

    def test_batches_are_asked_side_by_side(self):
        together = threading.Barrier(3, timeout=5)  # breaks unless three batches are at the model at once

        def runner(prompt, cfg):
            together.wait()
            return good_runner(prompt, cfg)
        cfg = self.cfg_with(("a",), llm_parallel=3)
        s = self.run_pipeline({"a": src(*posts(6))}, runner=runner, cfg=cfg)
        self.assertEqual((s.accepted, s.failed, s.errors), (6, 0, {}))

    def test_parallel_outage_marks_nothing_and_asks_no_more_batches(self):
        calls = []
        cfg = self.cfg_with(("a",), llm_parallel=3)
        s = self.run_pipeline({"a": src(*posts(14))}, runner=failing_on("", calls=calls), cfg=cfg)
        self.assertEqual((s.failed, s.accepted, s.queued), (0, 0, 14))
        self.assertLessEqual(len(calls), 2 * 4)  # three at once and the one sent after the first failure, tried twice
        self.assertIn("usage limit", s.errors["model"])
        self.assertEqual(self.attempts(*range(1, 11)), [("ready", 0)] * 10)

    def test_parallel_answer_that_came_during_an_outage_is_kept(self):
        cfg = self.cfg_with(("a",), llm_parallel=3)
        s = self.run_pipeline({"a": src(*posts(6))}, runner=failing_on(1, 2, 3, 4), cfg=cfg)
        self.assertEqual((s.failed, s.accepted, s.queued), (0, 2, 4))
        self.assertIn("model", s.errors)

    def test_parallel_failing_batch_between_good_ones_is_marked(self):
        cfg = self.cfg_with(("a",), llm_parallel=3)
        s = self.run_pipeline({"a": src(*posts(6))}, runner=failing_on(3, 4), cfg=cfg)
        self.assertEqual((s.failed, s.accepted), (2, 4))
        self.assertNotIn("model", s.errors)

    def test_single_batch_that_fails_is_not_marked(self):
        calls = []
        s = self.run_pipeline({"a": src(*posts(2))}, runner=failing_on(1, 2, calls=calls))
        self.assertEqual((len(calls), s.failed, s.queued), (2, 0, 2))
        self.assertIn("model", s.errors)
        self.assertEqual(self.attempts(1, 2), [("ready", 0)] * 2)

    def test_failing_batch_between_good_ones_is_marked_and_the_model_is_not_blamed(self):
        calls = []
        s = self.run_pipeline({"a": src(*posts(6))}, runner=failing_on(3, 4, calls=calls))
        self.assertEqual((s.failed, s.accepted, s.assessed, len(calls)), (2, 4, 4, 4))
        self.assertEqual(self.attempts(3, 4), [("ready", 1)] * 2)
        self.assertNotIn("model", s.errors)
        self.assertIn("usage limit", s.errors["failed"])

    def test_outage_after_a_good_batch_marks_nothing_and_stops(self):
        calls = []
        s = self.run_pipeline({"a": src(*posts(8))}, runner=failing_on(3, 4, 5, 6, 7, 8, calls=calls))
        self.assertEqual((len(calls), s.failed, s.accepted), (1 + 2 + 2, 0, 2))
        self.assertEqual(self.attempts(3, 4, 5, 6, 7, 8), [("ready", 0)] * 6)
        self.assertIn("usage limit", s.errors["model"])
        self.assertNotIn("failed", s.errors)

    def test_failing_first_batch_is_marked_when_the_second_one_works(self):
        s = self.run_pipeline({"a": src(*posts(4))}, runner=failing_on(1, 2))
        self.assertEqual((s.failed, s.accepted), (2, 2))
        self.assertEqual(self.attempts(1, 2), [("ready", 1)] * 2)
        self.assertEqual(self.attempts(3, 4), [("accepted", 0)] * 2)

    def test_failing_last_batch_is_not_marked(self):
        s = self.run_pipeline({"a": src(*posts(4))}, runner=failing_on(3, 4))
        self.assertEqual((s.failed, s.accepted), (0, 2))
        self.assertEqual(self.attempts(3, 4), [("ready", 0)] * 2)
        self.assertIn("model", s.errors)
        self.assertNotIn("failed", s.errors)

    def test_answer_without_any_id_of_the_batch_is_a_failing_batch(self):
        calls = []
        s = self.run_pipeline({"a": src(*posts(6))}, runner=failing_on(1, 2, 3, 4, calls=calls, how="foreign"))
        self.assertEqual((len(calls), s.failed, s.accepted), (2, 0, 0))  # an answer is not retried
        self.assertIn("не содержит ни одной вакансии пачки", s.errors["model"])
        self.assertEqual(self.attempts(*range(1, 7)), [("ready", 0)] * 6)

    def test_answer_without_any_id_between_good_batches_marks_that_batch(self):
        s = self.run_pipeline({"a": src(*posts(6))}, runner=failing_on(3, 4, how="foreign"))
        self.assertEqual((s.failed, s.accepted), (2, 4))
        self.assertIn("не содержит ни одной вакансии пачки", s.errors["failed"])

    def test_posting_missing_from_a_good_answer_is_marked_and_reported(self):
        def partial(prompt, cfg):
            ids = re.findall(r'<vacancy id="(\d+)"', prompt)
            return {"results": [{"id": ids[0], **good_facts()}]}
        s = self.run_pipeline({"a": src(*posts(2))}, runner=partial)
        self.assertEqual((s.accepted, s.failed), (1, 1))
        self.assertEqual(s.errors, {"failed": "в ответе модели нет вакансии"})

    def test_decide_crash_and_bad_fit_are_reported(self):
        facts = {1: good_facts(employment=5), 2: good_facts(fit="high")}
        s = self.run_pipeline({"a": src(*posts(2))}, runner=runner_with(lambda vid: facts[vid]))
        self.assertEqual((s.failed, s.accepted), (2, 0))
        self.assertIn("failed", s.errors)
        self.assertNotIn("model", s.errors)

    def test_failure_of_the_store_while_saving_is_reported_and_the_export_still_runs(self):
        for name in ("save_verdict", "mark_failed"):
            self.store.__dict__[name] = mock.Mock(side_effect=sqlite3.OperationalError("database is locked"))
        exports = []
        real = pipeline.export.export
        with mock.patch.object(pipeline.export, "export", side_effect=lambda *a, **k: exports.append(1) or real(*a, **k)):
            s = self.run_pipeline({"a": src(*posts(2))})
        self.assertIn("database is locked", s.errors["model"])
        self.assertEqual(len(exports), 1)
        self.assertTrue((self.cfg.out_dir / "vacancies.html").exists())

    def test_unreadable_profile_is_reported_and_marks_nothing(self):
        self.cv.unlink()
        calls = []
        s = self.run_pipeline({"a": src(php("1"))}, runner=runner_with(calls=calls))
        self.assertIn("profile", s.errors)
        self.assertEqual((calls, s.queued, s.failed), ([], 1, 0))
        self.assertEqual(self.status_of("1"), ("ready", 0))
        self.assertTrue((self.cfg.out_dir / "vacancies.html").exists())

    def test_profile_is_not_read_when_queue_is_empty(self):
        self.cv.unlink()
        s = self.run_pipeline({"a": src(nophp("1"))})
        self.assertEqual(s.errors, {})


class HimalayasPagingTest(Base):
    QUERIES = himalayas.QUERIES

    @staticmethod
    def job(q, n, i):
        return {"guid": f"https://himalayas.app/jobs/{q}-{n}-{i}", "title": "Java Developer", "companyName": f"Co{q}{n}{i}",
                "description": "Spring only.", "pubDate": 1797104552}

    def pages(self, extra=None):
        responses = {}
        for q in self.QUERIES:
            for n in (1, 2, 3):
                jobs = [self.job(q, n, i) for i in range(20)]
                if extra and (q, n) == ("php", 2):
                    jobs.append(extra)
                responses[f"https://himalayas.app/jobs/api/search?q={q}&sort=recent&page={n}"] = {"jobs": jobs}
            responses[f"https://himalayas.app/jobs/api/search?q={q}&sort=recent&page=4"] = {"jobs": []}
        return responses

    def run_himalayas(self, responses):
        def no_model(prompt, cfg):
            self.fail("the model must not be asked")
        http = FakeHttp(responses)
        cfg = self.cfg_with(("himalayas",))
        summary = pipeline.run(cfg, self.store, http, runner=no_model, now=NOW, sources={"himalayas": himalayas.fetch})
        return summary, http

    def count(self, q):
        return self.store._db.execute(
            "SELECT COUNT(*) FROM vacancies WHERE source_id LIKE ?", (f"%/{q}-%",)).fetchone()[0]

    def test_pages_past_the_first_are_read_and_a_known_page_stops_it_only_after_two(self):
        responses = self.pages()
        summary, http = self.run_himalayas(responses)
        self.assertEqual((summary.errors, summary.added), ({}, 60 * len(self.QUERIES)))
        self.assertEqual(self.count("php"), 60)
        summary, http = self.run_himalayas(responses)
        self.assertEqual(summary.added, 0)
        self.assertEqual([u[-1] for u in http.calls], ["1", "2"] * len(self.QUERIES))
        extra = self.job("php", 2, 99)
        summary, http = self.run_himalayas(self.pages(extra))
        self.assertEqual(summary.added, 1)
        self.assertEqual(self.store.is_known("himalayas", extra["guid"]), True)

    def test_board_country_list_does_not_filter_the_posting(self):
        def posting(name, countries):
            return {"guid": f"https://himalayas.app/jobs/{name}", "title": "Senior PHP Developer",
                    "companyName": name, "description": "PHP and Laravel.", "pubDate": 1797104552,
                    "locationRestrictions": countries}
        responses = {f"https://himalayas.app/jobs/api/search?q={q}&sort=recent&page=1": {"jobs": []}
                     for q in self.QUERIES}
        responses["https://himalayas.app/jobs/api/search?q=php&sort=recent&page=1"] = {"jobs": [
            posting("ph", ["Philippines", "Virgin Islands, U.S."]), posting("latam", ["Argentina", "Brazil"]),
            posting("any", [])]}
        responses["https://himalayas.app/jobs/api/search?q=php&sort=recent&page=2"] = {"jobs": []}
        calls = []
        cfg = self.cfg_with(("himalayas",))
        s = pipeline.run(cfg, self.store, FakeHttp(responses), runner=runner_with(calls=calls), now=NOW,
                         sources={"himalayas": himalayas.fetch})
        self.assertEqual((s.added, s.filtered, s.assessed), (3, 0, 3))
        self.assertIn("location: Philippines, Virgin Islands, U.S.", "".join(calls))


class FetchContextTest(Base):
    def test_sources_get_the_telegram_channels_of_the_config(self):
        seen = []

        def source(ctx):
            seen.append(ctx.telegram_channels)
            return iter(())

        cfg = self.cfg_with(("t",), telegram_channels=("remote_php_jobs",))
        pipeline.run(cfg, self.store, FakeHttp({}), runner=runner_with(), now=NOW, sources={"t": source})
        self.assertEqual(seen, [("remote_php_jobs",)])


class LaraJobsRetryTest(Base):
    LIST = ('<a class="job-row" href="/jobs/x-1"><span class="job-title">Laravel Dev</span>'
            '<span class="job-meta">Acme</span><time class="job-age" dateTime="2026-12-14">1d</time></a>')
    GOOD = ('<main id="main"><div class="job-description"><p>We use PHP and Laravel.</p></div>'
            '<a class="button-primary" href="/jobs/x-1/apply">Apply</a></main>')

    def run_lara(self, page):
        http = FakeHttp({"https://larajobs.com/": self.LIST, "https://larajobs.com/jobs/x-1": page})
        cfg = self.cfg_with(("larajobs",))
        summary = pipeline.run(cfg, self.store, http, runner=good_runner, now=NOW, sources={"larajobs": larajobs.fetch})
        return summary, http

    def test_unreadable_page_is_not_stored_and_is_requested_again(self):
        summary, http = self.run_lara("<html><body>Just a moment...</body></html>")
        self.assertEqual((summary.added, summary.fetched["larajobs"]), (0, 0))
        self.assertFalse(self.store.is_known("larajobs", "/jobs/x-1"))
        summary, http = self.run_lara(self.GOOD)
        self.assertIn("https://larajobs.com/jobs/x-1", http.calls)
        self.assertEqual((summary.added, summary.accepted), (1, 1))
        self.assertTrue(self.store.is_known("larajobs", "/jobs/x-1"))


class RunLockedTest(Base):
    def test_run_locked_refuses_second_run(self):
        cfg = self.cfg_with()
        cfg.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.store.close()
        cfg.db_path.unlink()
        with open(cfg.lock_path, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(pipeline.AlreadyRunning):
                pipeline.run_locked(cfg)
        self.assertFalse(cfg.db_path.exists())
        self.store = Store(":memory:")

    def test_run_locked_runs_and_releases_the_lock(self):
        cfg = self.cfg_with(("a",))
        kw = dict(http=FakeHttp({}), runner=good_runner, now=NOW, sources={"a": src(php("1"))})
        s = pipeline.run_locked(cfg, **kw)
        self.assertEqual(s.accepted, 1)
        s = pipeline.run_locked(cfg, **kw)  # lock was released, store was closed
        self.assertEqual(s.added, 0)

    def test_run_locked_creates_the_lock_directory(self):
        cfg = self.cfg_with(("a",))
        cfg = replace(cfg, lock_path=self.dir / "new" / "dir" / "run.lock")
        pipeline.run_locked(cfg, http=FakeHttp({}), runner=good_runner, now=NOW, sources={"a": src()})
        self.assertTrue(cfg.lock_path.exists())


class SummaryTest(Base):
    def test_format_summary_in_russian(self):
        sources = {"a": src(php("1"), nophp("2")), "bad": boom}
        s = self.run_pipeline(sources, names=("a", "bad"))
        text = pipeline.format_summary(s, self.cfg)
        lines = text.splitlines()
        self.assertEqual(lines[0], "a: 2")
        self.assertTrue(lines[1].startswith("bad: ошибка: RuntimeError: it broke"))
        self.assertIn("Новых: 2, отфильтровано локально: 1, дубликатов: 0", text)
        self.assertIn("Проверено: 1 (принято 1, отклонено 0), с ошибкой: 0", text)
        self.assertIn("В очереди: 0", text)
        self.assertIn(f"Файл: {self.cfg.out_dir / 'vacancies.html'} (новых вакансий: 1)", text)

    def test_format_summary_shows_model_and_profile_errors_without_control_characters(self):
        s = pipeline.RunSummary(errors={"model": "usage\x1b[31m limit", "profile": "no\x00 cv"})
        text = pipeline.format_summary(s, self.cfg_with(("a",)))
        self.assertIn("Модель: ошибка: usage[31m limit", text)
        self.assertIn("Профиль: ошибка: no cv", text)
        self.assertIsNone(re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text))

    def test_format_summary_shows_the_check_failure_line(self):
        s = pipeline.RunSummary(errors={"failed": "в ответе модели нет вакансии"})
        text = pipeline.format_summary(s, self.cfg_with(("a",)))
        self.assertIn("Сбой проверки: в ответе модели нет вакансии", text)


class ProblemsTest(Base):
    def test_problem_lines_order_and_content(self):
        cfg = self.cfg_with(("a", "b", "c"))
        self.store.add(php("1"), "error", "", STAMP)
        s = pipeline.RunSummary(errors={"c": "HttpError:\n503", "a": "boom", "model": "usage\x07 limit",
                                        "profile": "no cv", "failed": "в ответе модели нет вакансии",
                                        "export": "ignored here"})
        self.assertEqual(pipeline.problem_lines(s, cfg, self.store), [
            "a: boom", "c: HttpError: 503", "Профиль: no cv", "Модель: usage limit",
            "Сбой проверки: в ответе модели нет вакансии", "Не удалось проверить за три попытки: 1"])

    def test_problem_lines_empty_when_nothing_is_wrong(self):
        self.assertEqual(pipeline.problem_lines(pipeline.RunSummary(), self.cfg_with(("a",)), self.store), [])

    def test_failing_source_is_on_the_page(self):
        self.run_pipeline({"bad": boom, "a": src(php("1"))})
        self.assertIn('<div class="problems">', self.html())
        self.assertIn("bad: RuntimeError: it broke", self.html())

    def test_page_has_no_problems_block_after_a_clean_run(self):
        self.run_pipeline({"a": src(php("1"))})
        self.assertNotIn('class="problems"', self.html())

    def test_queue_is_noted_on_the_page(self):
        self.run_pipeline({"a": src(*posts(2))}, runner=failing_on(1, 2))
        self.assertIn("в очереди на проверку: 2", self.html())
        self.assertIn("Модель: AssessError: usage limit", self.html())

    def test_format_summary_leaves_out_the_file_line_when_the_export_failed(self):
        s = pipeline.RunSummary(errors={"export": "OSError: disk full"})
        text = pipeline.format_summary(s, self.cfg_with(("a",)))
        self.assertIn("Выгрузка: ошибка: OSError: disk full", text)
        self.assertNotIn("Файл:", text)

    def test_notification_problems_are_plain_sentences(self):
        cfg = self.cfg_with(("a", "b"))
        problems = lambda errors: pipeline.notification_problems(pipeline.RunSummary(errors=errors), cfg)
        self.assertEqual(problems({"a": "x"}), [])  # one board down is not worth a notification
        self.assertEqual(problems({"a": "x", "b": "y", "model": "z"}),
                         ["Нет связи: не ответили все источники и модель"])
        self.assertEqual(problems({"a": "x", "b": "y"}), ["Не ответил ни один источник вакансий"])
        self.assertEqual(problems({"a": "x", "model": "z"}),
                         ["Модель не ответила, проверка вакансий отложена до следующего запуска"])
        self.assertEqual(problems({"export": "x", "a": "y", "profile": "z"}),
                         ["Не удалось прочитать резюме, проверка вакансий не выполнена",
                          "Не удалось записать файл выгрузки"])


class NotifyTest(unittest.TestCase):
    def call(self, accepted, which=lambda name: "/usr/bin/notify-send", enabled=True, run=None, problems=()):
        calls = []
        def fake_run(argv, **kw):
            calls.append((argv, kw))
        shown = pipeline.notify(accepted, Path("/o/vacancies.html"), enabled, which=which, run=run or fake_run,
                                problems=problems)
        return shown, calls

    def test_problem_without_accepted_postings_is_notified(self):
        shown, calls = self.call(0, problems=["Нет связи", "Не удалось записать файл выгрузки"])
        self.assertTrue(shown)
        body = calls[0][0][2]
        self.assertEqual(body, "Нет связи\nНе удалось записать файл выгрузки\nПодробности: /o/vacancies.html")
        self.assertNotIn("Новых вакансий", body)

    def test_accepted_and_problem_are_both_in_the_body(self):
        body = self.call(2, problems=["Не удалось прочитать резюме"])[1][0][0][2]
        self.assertEqual(body, "Новых вакансий: 2\nНе удалось прочитать резюме\nПодробности: /o/vacancies.html")

    def test_nothing_to_say_attempts_nothing(self):
        self.assertEqual(self.call(0, problems=()), (False, []))
        self.assertEqual(self.call(0, problems=["Модель"], enabled=False), (False, []))

    def test_shown_with_title_body_and_timeout(self):
        shown, calls = self.call(3)
        self.assertTrue(shown)
        argv, kw = calls[0]
        self.assertEqual(argv[0], "/usr/bin/notify-send")
        self.assertEqual(argv[1:3], ["jobhunt", "Новых вакансий: 3\n/o/vacancies.html"])
        self.assertEqual((kw["check"], kw["timeout"]), (False, 10))

    def test_not_shown_without_accepted_tool_or_permission(self):
        self.assertEqual(self.call(0), (False, []))
        self.assertEqual(self.call(2, which=lambda name: None), (False, []))
        self.assertEqual(self.call(2, enabled=False), (False, []))

    def test_failure_of_notification_is_ignored(self):
        import subprocess
        for exc in (OSError("no"), subprocess.TimeoutExpired("x", 10)):
            def run(argv, **kw):
                raise exc
            self.assertTrue(self.call(1, run=run)[0])  # attempted, error swallowed


if __name__ == "__main__":
    unittest.main()
