import datetime
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from jobhunt.config import Config
from jobhunt.export import export, format_salary, render_html, safe_link
from jobhunt.model import Vacancy
from jobhunt.store import Store, StoredVacancy

RUN = "2026-12-15T09:00:00"
GENERATED = "2026-12-15 09:30"


def acc(id=1, title="PHP Engineer", company="Acme", url="https://a.example/job", apply_url="",
        contacts=(), summary="Кратко", decided_at=RUN, first_seen=RUN, fit=80, flags=None,
        facts=None, location="", posted_at="2026-12-14", source="src"):
    base = {
        "php_role": True, "seniority": "senior", "remote": True, "geo_ok": "yes",
        "geo_note": "весь мир", "russia": "ok", "employment": ["full_time"],
        "salary_min_usd_month": None, "salary_max_usd_month": None, "salary_note": "",
        "contacts": list(contacts), "fit": fit, "summary": summary,
    }
    if facts is not None:
        base = facts
    if flags is None:
        flags = ["зарплата не указана"]  # the acceptance rules add this flag when there is no salary
    v = Vacancy(source=source, source_id=str(id), url=url, title=title, company=company,
                location=location, posted_at=posted_at, apply_url=apply_url)
    return StoredVacancy(id=id, vacancy=v, status="accepted", reason="", facts=base, fit=fit,
                         flags=list(flags), first_seen=first_seen, decided_at=decided_at)


def rej(id=100, title="Laravel dev", company="Beta", reason="география: US only", source="src",
        url="https://b.example/job"):
    v = Vacancy(source=source, source_id=str(id), url=url, title=title, company=company)
    return StoredVacancy(id=id, vacancy=v, status="rejected", reason=reason, facts={}, fit=0,
                         flags=[], first_seen=RUN, decided_at=RUN)


class ExportTest(unittest.TestCase):
    def test_format_salary(self):
        self.assertEqual(format_salary({"salary_min_usd_month": None, "salary_max_usd_month": None, "salary_note": ""}), "не указана")
        self.assertEqual(format_salary({"salary_min_usd_month": 5000.0, "salary_max_usd_month": 7000, "salary_note": "EUR 70-90k/yr"}), "$5000–7000/мес · EUR 70-90k/yr")
        self.assertEqual(format_salary({"salary_min_usd_month": 5000, "salary_max_usd_month": None, "salary_note": ""}), "от $5000/мес")
        self.assertEqual(format_salary({"salary_min_usd_month": None, "salary_max_usd_month": 7000, "salary_note": ""}), "до $7000/мес")

    def test_format_salary_tolerates_garbage(self):
        self.assertEqual(format_salary({}), "не указана")
        self.assertEqual(format_salary({"salary_min_usd_month": "lots", "salary_max_usd_month": True, "salary_note": None}), "не указана")

    def test_huge_salary_is_not_a_salary(self):
        huge = 10**400
        self.assertEqual(format_salary({"salary_min_usd_month": huge}), "не указана")
        self.assertEqual(format_salary({"salary_min_usd_month": huge, "salary_max_usd_month": 7000}), "до $7000/мес")
        facts = {"salary_min_usd_month": huge, "salary_max_usd_month": -huge}
        h = render_html([acc(facts=facts)], [], GENERATED, RUN)
        self.assertIn("<td>не указана</td>", h)

    def test_safe_link(self):
        self.assertEqual(safe_link("https://a.example/x"), "https://a.example/x")
        self.assertEqual(safe_link("  HTTP://a.example/x "), "HTTP://a.example/x")
        for bad in ("javascript:alert(1)", "data:text/html,x", "/relative", "", "JaVaScRiPt:alert(1)",
                    "https://", "https://a.example/x y", "https://a.example/\nx", "https://[bad/x", "ftp://a.example/"):
            self.assertEqual(safe_link(bad), "", bad)

    def test_html_lists_accepted_with_links_and_contacts(self):
        h = render_html([acc(title="Senior PHP Engineer", url="https://a.example/job", contacts=["jobs@acme.example", "https://a.example/apply"], apply_url="https://a.example/form")], [], GENERATED, RUN)
        for part in ('href="https://a.example/job"', "Senior PHP Engineer", 'href="mailto:jobs@acme.example"', 'href="https://a.example/apply"', "зарплата не указана"):
            self.assertIn(part, h)
        self.assertIn('target="_blank" rel="noopener noreferrer"', h)

    def test_html_head_and_header_line(self):
        h = render_html([acc(id=1), acc(id=2)], [], "2026-12-16 10:45", RUN)
        for part in ('<html lang="ru">', '<meta charset="utf-8">', '<meta name="referrer" content="no-referrer">',
                     "default-src 'none'; style-src 'unsafe-inline'", "prefers-color-scheme: dark"):
            self.assertIn(part, h)
        self.assertIn('<p class="meta">Собрано 2026-12-16 10:45 · порция от 2026-12-15 09:00 · вакансий: 2</p>', h)
        self.assertNotIn("<script", h)
        self.assertNotIn(" onerror", h)

    def test_html_has_no_apply_link(self):
        h = render_html([acc(url="https://a.example/job", apply_url="https://a.example/form")], [], GENERATED, RUN)
        self.assertNotIn("Отклик", h)
        self.assertNotIn("https://a.example/form", h)
        self.assertIn('href="https://a.example/job"', h)
        self.assertIn("<th>Контакты</th>", h)

    def test_html_empty(self):
        h = render_html([], [], GENERATED, RUN)
        self.assertIn("Подходящих вакансий пока нет", h)
        self.assertNotIn("<table class=\"main\"", h)

    def test_html_escapes_hostile_text_and_drops_hostile_links(self):
        h = render_html([acc(title='<script>alert(1)</script>', url="javascript:alert(1)", company='"><img src=x onerror=1>', contacts=["javascript:alert(2)", "<b>c</b>@x.example"], summary="<b>x</b>", apply_url="javascript:alert(3)", flags=["<s>f</s>"], source="<u>s</u>")], [rej(title="<i>t</i>", reason="<u>r</u>", url="javascript:x")], GENERATED, RUN)
        for bad in ("<script>alert(1)", "<img src=x", 'href="javascript:', "<b>x</b>", "<b>c</b>", "<i>t</i>", "<u>r</u>", "<u>s</u>", "<s>f</s>"):
            self.assertNotIn(bad, h)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", h)
        self.assertIn("javascript:alert(2)", h)  # shown as plain text

    def test_html_notes_come_only_from_flags(self):
        h = render_html([acc(flags=["зарплата не указана", "география неясна", "география неясна"])], [], GENERATED, RUN)
        self.assertEqual(h.count("зарплата не указана"), 1)
        self.assertEqual(h.count("география неясна"), 1)
        h = render_html([acc(flags=[])], [], GENERATED, RUN)
        self.assertNotIn("зарплата не указана", h)
        self.assertIn("<td>не указана</td>", h)

    def test_html_date_and_fit_cells_do_not_wrap(self):
        h = render_html([acc()], [], GENERATED, RUN)
        self.assertIn("td.fit, td.date { white-space: nowrap", h)
        self.assertIn('<td class="date">2026-12-14</td>', h)

    def test_html_keeps_input_order(self):
        h = render_html([acc(id=1, title="Zzz"), acc(id=2, title="Aaa")], [], GENERATED, RUN)
        self.assertLess(h.index("Zzz"), h.index("Aaa"))

    def test_html_rejected_block(self):
        h = render_html([], [rej(title="Laravel dev", reason="география: US only")], GENERATED, RUN)
        self.assertIn("Отсеяно после проверки: 1", h)
        self.assertIn("география: US only", h)

    def test_html_renders_accepted_with_empty_or_odd_facts(self):
        for facts in ({}, {"contacts": "a@b.example", "employment": "full_time", "salary_min_usd_month": "x", "summary": None, "geo_note": None},
                      {"contacts": [None, 5, "a@b.example"], "employment": [None, "weird"]}):
            h = render_html([acc(facts=facts, location="Лиссабон")], [], GENERATED, RUN)
            self.assertIn("не указана", h)
        self.assertIn("Лиссабон", h)
        self.assertIn('href="mailto:a@b.example"', h)
        self.assertIn("weird", h)

    def test_html_problems_block_under_the_header_line_with_escaped_items(self):
        h = render_html([acc()], [], GENERATED, RUN, problems=["himalayas: HttpError: 503", "Модель: <b>bold</b>"])
        self.assertIn('<div class="problems">', h)
        self.assertIn("Проблемы последнего запуска", h)
        self.assertEqual(h.count("<li>"), 2)
        self.assertIn("<li>himalayas: HttpError: 503</li>", h)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", h)
        self.assertNotIn("<b>bold</b>", h)
        self.assertLess(h.index('class="meta"'), h.index('<div class="problems">'))
        self.assertLess(h.index('<div class="problems">'), h.index('<div class="wrap">'))
        self.assertNotIn("<script", h)
        self.assertIn("Content-Security-Policy", h)

    def test_html_without_problems_has_no_block(self):
        for h in (render_html([acc()], [], GENERATED, RUN), render_html([], [], GENERATED, RUN, problems=[])):
            self.assertNotIn('<div class="problems">', h)
            self.assertNotIn("Проблемы последнего запуска", h)

    def test_html_queue_note_ends_the_header_line(self):
        h = render_html([acc()], [], GENERATED, RUN, queued=7)
        self.assertRegex(h, r'<p class="meta">[^<]* · в очереди на проверку: 7</p>')
        self.assertNotIn("в очереди", render_html([acc()], [], GENERATED, RUN, queued=0))

    def test_email_with_query_or_path_characters_is_plain_text(self):
        for contact in ("a@b.co?subject=x", "a@b.co&x=1", "a@b.co%20x", "a@b.co/path"):
            h = render_html([acc(contacts=[contact])], [], GENERATED, RUN)
            self.assertNotIn("mailto:", h, contact)
        self.assertIn('href="mailto:a@b.example"', render_html([acc(contacts=["a@b.example"])], [], GENERATED, RUN))

    def test_html_labels(self):
        h = render_html([acc(facts={"employment": ["full_time", "contract", "part_time", "internship", "other", "x"]}, posted_at="")], [], GENERATED, RUN)
        self.assertIn("full-time, контракт, part-time, стажировка, другое, x", h)
        self.assertIn("—", h)

    def test_html_has_no_new_highlight(self):
        h = render_html([acc(id=1), acc(id=2)], [rej()], GENERATED, RUN)
        self.assertNotIn('class="new"', h)
        self.assertNotIn("tr.new", h)

    def test_html_header_line_without_a_batch(self):
        h = render_html([], [], GENERATED, "")
        self.assertIn('<p class="meta">Собрано 2026-12-15 09:30 · вакансий: 0</p>', h)
        self.assertNotIn("порция от", h)

    def test_html_archive_link_follows_the_table_and_the_rejected_block(self):
        link = '<p class="meta"><a href="archive/">Прежние порции</a></p>'
        h = render_html([acc()], [rej()], GENERATED, RUN, archive_link=True)
        self.assertEqual(h.count(link), 1)
        self.assertGreater(h.index(link), h.index("</details>"))
        self.assertEqual(h.count('href="archive/"'), 1)
        self.assertEqual(h.count('href="'), h.count('href="http') + 1)  # the only relative link
        self.assertNotIn("archive/", render_html([acc()], [rej()], GENERATED, RUN))


def _add(s: Store, sid: str, title: str, status: str, fit: int = 70) -> None:
    vid = s.add(Vacancy(source="s", source_id=sid, url="https://a.example/" + sid, title=title, company="Acme"),
                "ready", "", RUN)
    s.save_verdict(vid, status, "причина" if status == "rejected" else "", {"contacts": []}, fit, [], RUN)


class ExportBatchTest(unittest.TestCase):
    T1 = datetime.datetime(2026, 12, 15, 9, 30, 5)
    T2 = datetime.datetime(2026, 12, 15, 14, 0, 0)
    T3 = datetime.datetime(2026, 12, 16, 9, 0, 0)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "nested" / "out"
        self.cfg = replace(_cfg(), out_dir=self.out)
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)

    def page(self, name="vacancies.html", folder=None):
        return ((folder or self.out) / name).read_text(encoding="utf-8")

    def archive(self):
        return sorted(p.name for p in (self.out / "archive").iterdir()) if (self.out / "archive").exists() else []

    def stamps(self):
        return [r[0] for r in self.store._db.execute("SELECT exported_at FROM vacancies ORDER BY id")]

    def first_batch(self):
        _add(self.store, "1", "First PHP", "accepted", 60)
        _add(self.store, "2", "Second PHP", "accepted", 90)
        _add(self.store, "3", "Rejected Laravel", "rejected")
        return export(self.store, self.cfg, self.T1)

    def test_first_export_creates_a_batch_and_its_archive_copy(self):
        self.assertEqual(self.first_batch(), 2)
        page = self.page()
        self.assertIn("First PHP", page)
        self.assertIn("Second PHP", page)
        self.assertLess(page.index("Second PHP"), page.index("First PHP"))  # fit DESC
        self.assertGreater(page.index("Rejected Laravel"), page.index("<details>"))
        self.assertIn("Собрано 2026-12-15 09:30 · порция от 2026-12-15 09:30 · вакансий: 2", page)
        self.assertEqual(self.archive(), ["vacancies-2026-12-15-093005.html"])
        self.assertEqual(self.stamps(), ["2026-12-15T09:30:05"] * 3)

    def test_second_export_with_nothing_new_keeps_the_batch(self):
        self.first_batch()
        before = {n: (self.out / "archive" / n).read_bytes() for n in self.archive()}
        self.assertEqual(export(self.store, self.cfg, self.T2), 0)
        page = self.page()
        self.assertIn("First PHP", page)
        self.assertIn("Second PHP", page)
        self.assertIn("Rejected Laravel", page)
        self.assertIn("Собрано 2026-12-15 14:00 · порция от 2026-12-15 09:30 · вакансий: 2", page)
        self.assertEqual(self.archive(), sorted(before))
        self.assertEqual(self.stamps(), ["2026-12-15T09:30:05"] * 3)

    def test_next_batch_replaces_the_page_and_leaves_the_first_archive_alone(self):
        self.first_batch()
        first_archive = (self.out / "archive" / "vacancies-2026-12-15-093005.html").read_bytes()
        export(self.store, self.cfg, self.T2)
        _add(self.store, "4", "Third PHP", "accepted")
        _add(self.store, "5", "Another rejected", "rejected")
        self.assertEqual(export(self.store, self.cfg, self.T3), 1)
        page = self.page()
        self.assertIn("Third PHP", page)
        self.assertIn("Another rejected", page)
        for old in ("First PHP", "Second PHP", "Rejected Laravel"):
            self.assertNotIn(old, page)
        self.assertIn("порция от 2026-12-16 09:00", page)
        self.assertEqual(len(self.archive()), 2)
        self.assertEqual((self.out / "archive" / "vacancies-2026-12-15-093005.html").read_bytes(), first_archive)
        self.assertIn("Third PHP", self.page("vacancies-2026-12-16-090000.html", self.out / "archive"))

    def test_rejected_alone_make_no_batch_and_wait_for_the_next_one(self):
        _add(self.store, "1", "Rejected Laravel", "rejected")
        self.assertEqual(export(self.store, self.cfg, self.T1), 0)
        self.assertEqual(self.archive(), [])
        self.assertEqual(self.stamps(), [""])
        self.assertIn("Подходящих вакансий пока нет", self.page())
        self.assertNotIn("Rejected Laravel", self.page())
        _add(self.store, "2", "New PHP", "accepted")
        self.assertEqual(export(self.store, self.cfg, self.T2), 1)
        self.assertIn("Rejected Laravel", self.page())
        self.assertEqual(self.stamps(), ["2026-12-15T14:00:00"] * 2)

    def test_empty_store_writes_an_empty_page_without_archive(self):
        self.assertEqual(export(self.store, self.cfg, self.T1), 0)
        self.assertIn('<p class="meta">Собрано 2026-12-15 09:30 · вакансий: 0</p>', self.page())
        self.assertEqual(self.archive(), [])
        self.assertNotIn('href="archive/"', self.page())

    def test_unwritable_archive_raises_and_stamps_nothing(self):
        _add(self.store, "1", "First PHP", "accepted")
        _add(self.store, "2", "Rejected Laravel", "rejected")
        self.out.mkdir(parents=True)
        (self.out / "archive").write_text("not a directory", encoding="utf-8")
        with self.assertRaises(OSError):
            export(self.store, self.cfg, self.T1)
        self.assertEqual(self.stamps(), ["", ""])
        self.assertFalse((self.out / "vacancies.html").exists())

    def test_archive_copy_has_no_problems_queue_note_or_link_but_the_main_page_has(self):
        self.assertEqual(self.first_batch(), 2)
        _add(self.store, "4", "Third PHP", "accepted")
        export(self.store, self.cfg, self.T2, problems=["Модель: down"], queued=3)
        main = self.page()
        archived = self.page("vacancies-2026-12-15-140000.html", self.out / "archive")
        self.assertIn("Модель: down", main)
        self.assertIn("в очереди на проверку: 3", main)
        self.assertEqual(main.count('href="archive/"'), 1)
        self.assertNotIn("Модель: down", archived)
        self.assertNotIn("Проблемы последнего запуска", archived)
        self.assertNotIn("в очереди", archived)
        self.assertNotIn("archive/", archived)
        self.assertIn("Third PHP", archived)

    def test_first_batch_main_page_already_links_to_the_archive(self):
        self.first_batch()
        self.assertEqual(self.page().count('href="archive/"'), 1)
        self.assertNotIn('href="archive/"', self.page("vacancies-2026-12-15-093005.html", self.out / "archive"))

    def test_no_page_marks_rows_as_new(self):
        self.first_batch()
        export(self.store, self.cfg, self.T2)
        for path in (self.out / "vacancies.html", *(self.out / "archive").glob("*.html")):
            self.assertNotIn('class="new"', path.read_text(encoding="utf-8"))

    def test_only_the_expected_files_are_left_behind(self):
        self.first_batch()
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["archive", "vacancies.html"])
        self.assertEqual(self.archive(), ["vacancies-2026-12-15-093005.html"])

    def test_fit_below_the_threshold_is_never_on_a_page(self):
        cfg = replace(self.cfg, min_fit=40)
        _add(self.store, "1", "Strong PHP", "accepted", 40)
        _add(self.store, "2", "Weak PHP", "accepted", 39)
        self.assertEqual(export(self.store, cfg, self.T1), 2)
        for page in (self.page(), self.page("vacancies-2026-12-15-093005.html", self.out / "archive")):
            self.assertIn("Strong PHP", page)
            self.assertNotIn("Weak PHP", page)
            self.assertIn("вакансий: 1", page)
        export(self.store, cfg, self.T2)  # the page rebuilt from the same batch
        self.assertIn("Strong PHP", self.page())
        self.assertNotIn("Weak PHP", self.page())
        self.assertEqual(self.stamps(), ["2026-12-15T09:30:05"] * 2)


def _cfg() -> Config:
    p = Path("/nonexistent")
    return Config(root=p, db_path=p, out_dir=p, llm_cwd=p, lock_path=p, cv_path=p, max_age_days=14,
                  salary_min_usd_month=0, employment=(), sources=(),
                  llm_command="", llm_model="", llm_effort="", llm_batch_size=1, llm_max_batches=1,
                  llm_timeout_sec=1, user_agent="t")


if __name__ == "__main__":
    unittest.main()
