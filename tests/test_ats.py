import json
import threading
import unittest

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources import REMOTE_ONLY, SOURCES, FetchContext, ats
from jobhunt.store import AtsProbe, Store
from tests.fakes import FakeHttp

TODAY = "2026-12-18"
CUTOFF = "2026-11-18"
NOW = "2026-12-18T09:00:00"
SITES = ("breezy", "greenhouse", "lever", "ashby", "recruitee")


def url(site, slug):
    return ats.SITES[site].format(slug=slug)


def not_found():
    return HttpError("not found", status=404)


class Base(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self._n = 0

    def company(self, name, reason=""):
        self._n += 1
        self.store.add(Vacancy(source="s", source_id=str(self._n), url="u", title="PHP dev", company=name),
                       "ready", reason, NOW)

    def ctx(self, responses):
        http = FakeHttp(responses)
        known = self.store.known_ids()  # like the pipeline: the store itself is not for other threads
        return FetchContext(http, CUTOFF, lambda source, source_id: (source, source_id) in known, today=TODAY, store=self.store), http

    def all_missing(self, slug, **overrides):
        responses = {url(site, slug): not_found() for site in SITES}
        responses.update(overrides)
        return responses


class SlugTest(unittest.TestCase):
    def test_slugs(self):
        self.assertEqual(ats.slugs("CaptainBook"), ["captainbook"])
        self.assertEqual(ats.slugs("Captain Book Ltd."), ["captainbook", "captain-book"])
        self.assertEqual(ats.slugs("Acme, Inc."), ["acme"])
        self.assertEqual(ats.slugs("Café GmbH"), ["cafe"])

    def test_company_key(self):
        self.assertEqual(ats.company_key("Captain Book Ltd."), "captain book")
        self.assertEqual(ats.company_key("CAPTAIN-BOOK"), "captain book")

    def test_dotted_and_multi_word_legal_endings_are_stripped(self):
        for name, expected in (("Acme s.r.o.", ["acme"]), ("Foo B.V.", ["foo"]), ("Bar S.A.", ["bar"]),
                               ("Baz A/S", ["baz"]), ("Qux S.r.l.", ["qux"]), ("10Clouds Sp. z o.o.", ["10clouds"]),
                               ("Acme GmbH & Co. KG", ["acme"]), ("Northwind SE", ["northwind"])):
            self.assertEqual(ats.slugs(name), expected, name)

    def test_address_longer_than_a_host_label_is_dropped(self):
        self.assertEqual(ats.slugs("a" * 64), [])
        name = "Alpha Beta Gamma Delta Epsilon Zeta Theta Iota Kappa Lambda Mu Nu"  # 54 run together, 65 hyphenated
        self.assertEqual(ats.slugs(name), ["alphabetagammadeltaepsilonzetathetaiotakappalambdamunu"])

    def test_names_without_a_usable_slug(self):
        for name in ("Компания скрыта (Банк)", "[Hidden Company]", "Inc. LLC", "", "  "):
            self.assertEqual(ats.slugs(name), [], name)


class FakeHttpExceptionTest(unittest.TestCase):
    def test_a_canned_exception_is_raised(self):
        http = FakeHttp({"u": not_found()})
        with self.assertRaises(HttpError) as cm:
            http.get_json("u")
        self.assertEqual(cm.exception.status, 404)


class ProbeTest(Base):
    def test_names_without_a_usable_slug_make_no_requests(self):
        for name in ("Компания скрыта (Банк)", "[Hidden Company]", "Inc. LLC"):
            self.company(name)
        ctx, http = self.ctx({})
        self.assertEqual(list(ats.fetch(ctx)), [])
        self.assertEqual(http.calls, [])

    def test_job_boards_named_as_the_company_are_not_probed(self):
        # LaraJobs lists Jobgether as the company; its own Lever board is ~49 MB of every trade
        self.company("Jobgether")
        ctx, http = self.ctx({})
        self.assertEqual(list(ats.fetch(ctx)), [])
        self.assertEqual(http.calls, [])

    def test_404_is_missing_and_found_is_remembered(self):
        self.company("CaptainBook")
        ctx, _ = self.ctx(self.all_missing("captainbook", **{url("breezy", "captainbook"): []}))
        list(ats.fetch(ctx))
        got = {(p.site, p.slug, p.result, p.checked_at) for p in self.store.ats_probes()}
        self.assertEqual(got, {("breezy", "captainbook", "found", TODAY),
                               *((s, "captainbook", "missing", TODAY) for s in SITES[1:])})
        self.assertEqual({p.company for p in self.store.ats_probes()}, {"CaptainBook"})

    def test_found_board_is_read_every_run_and_not_probed_again(self):
        self.company("CaptainBook")
        self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", "breezy", "captainbook", "found", "2026-11-01"))
        for site in SITES[1:]:
            self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", site, "captainbook", "missing", TODAY))
        ctx, http = self.ctx({url("breezy", "captainbook"): []})
        list(ats.fetch(ctx))
        self.assertEqual(http.calls, [url("breezy", "captainbook")])

    def test_found_board_that_answers_404_becomes_missing(self):
        self.company("CaptainBook")
        self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", "breezy", "captainbook", "found", "2026-11-01"))
        for site in SITES[1:]:
            self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", site, "captainbook", "missing", TODAY))
        ctx, _ = self.ctx({url("breezy", "captainbook"): not_found()})
        list(ats.fetch(ctx))
        breezy = [p for p in self.store.ats_probes() if p.site == "breezy"][0]
        self.assertEqual((breezy.result, breezy.checked_at), ("missing", TODAY))

    def test_non_list_answer_or_timeout_is_unknown_and_retried_without_an_error(self):
        self.company("Boldare")
        self.company("CaptainBook")
        responses = self.all_missing("captainbook", **{url("breezy", "captainbook"): "<html>landing</html>",
                                                      url("greenhouse", "captainbook"): HttpError("timeout")})
        responses.update(self.all_missing("boldare"))
        ctx, http = self.ctx(responses)
        list(ats.fetch(ctx))  # a new company that did not answer clearly is not an error of the source
        self.assertEqual(len([u for u in http.calls if "boldare" in u]), len(SITES))  # the others are still probed
        unknown = {(p.site, p.result, p.failures) for p in self.store.ats_probes()
                   if p.company == "CaptainBook" and p.result != "missing"}
        self.assertEqual(unknown, {("breezy", "unknown", 1), ("greenhouse", "unknown", 1)})
        ctx, http = self.ctx(self.all_missing("captainbook"))
        list(ats.fetch(ctx))
        self.assertEqual(sorted(http.calls), sorted([url("breezy", "captainbook"), url("greenhouse", "captainbook")]))

    def test_three_unclear_answers_in_a_row_count_as_missing(self):
        self.company("CaptainBook")
        for run in range(1, ats.UNKNOWN_RUNS + 1):
            ctx, _ = self.ctx(self.all_missing("captainbook", **{url("breezy", "captainbook"): HttpError("refused")}))
            list(ats.fetch(ctx))
            breezy = [p for p in self.store.ats_probes() if p.site == "breezy"][0]
            expected = ("missing", 0) if run == ats.UNKNOWN_RUNS else ("unknown", run)
            self.assertEqual((breezy.result, breezy.failures), expected, run)
        ctx, http = self.ctx({})
        list(ats.fetch(ctx))
        self.assertEqual(http.calls, [])  # rechecked after 30 days, like any missing address

    def test_410_counts_as_missing(self):
        self.company("CaptainBook")
        ctx, _ = self.ctx(self.all_missing("captainbook", **{url("breezy", "captainbook"): HttpError("gone", status=410)}))
        list(ats.fetch(ctx))
        breezy = [p for p in self.store.ats_probes() if p.site == "breezy"][0]
        self.assertEqual(breezy.result, "missing")

    def test_found_board_that_fails_stays_found_is_reported_and_after_three_runs_is_missing(self):
        self.company("CaptainBook")
        self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", "breezy", "captainbook", "found", "2026-11-01"))
        for site in SITES[1:]:
            self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", site, "captainbook", "missing", TODAY))
        for run in range(1, ats.UNKNOWN_RUNS + 1):
            ctx, _ = self.ctx({url("breezy", "captainbook"): HttpError("timeout")})
            with self.assertRaises(HttpError) as err:
                list(ats.fetch(ctx))
            self.assertIn("hiring sites did not answer: 1", str(err.exception))
            breezy = [p for p in self.store.ats_probes() if p.site == "breezy"][0]
            expected = ("missing", 0) if run == ats.UNKNOWN_RUNS else ("found", run)
            self.assertEqual((breezy.result, breezy.failures), expected, run)

    def test_found_board_that_answers_again_forgets_its_failures(self):
        self.company("CaptainBook")
        self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", "breezy", "captainbook", "found", "2026-11-01", 2))
        for site in SITES[1:]:
            self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", site, "captainbook", "missing", TODAY))
        ctx, _ = self.ctx({url("breezy", "captainbook"): []})
        list(ats.fetch(ctx))
        breezy = [p for p in self.store.ats_probes() if p.site == "breezy"][0]
        self.assertEqual((breezy.result, breezy.failures), ("found", 0))

    def test_missing_is_rechecked_after_30_days(self):
        for checked, expect_request in (("2026-11-15", True), ("2026-11-20", False)):
            with self.subTest(checked=checked):
                self.setUp()
                self.company("CaptainBook")
                for site in SITES:
                    self.store.save_ats_probe(AtsProbe("captainbook", "CaptainBook", site, "captainbook", "missing", checked))
                ctx, http = self.ctx(self.all_missing("captainbook"))
                list(ats.fetch(ctx))
                self.assertEqual(bool(http.calls), expect_request)

    def test_at_most_40_companies_are_probed_per_run(self):
        names = [f"Company{i:02d}" for i in range(45)]
        responses = {}
        for name in names:
            self.company(name)
            responses.update(self.all_missing(name.lower()))
        ctx, http = self.ctx(responses)
        list(ats.fetch(ctx))
        probed = {u.split("company")[1][:2] for u in http.calls}
        self.assertEqual(len(probed), ats.PROBE_COMPANIES_PER_RUN)
        self.assertEqual(len(http.calls), ats.PROBE_COMPANIES_PER_RUN * len(SITES))

    def test_one_company_per_key(self):
        self.company("Captain Book")
        self.company("CAPTAIN-BOOK Ltd")
        responses = {**self.all_missing("captainbook"), **self.all_missing("captain-book")}
        ctx, http = self.ctx(responses)
        list(ats.fetch(ctx))
        self.assertEqual(len(http.calls), len(SITES) * 2)

    def test_registered_and_mixed(self):
        self.assertIs(SOURCES["ats"], ats.fetch)
        self.assertNotIn("ats", REMOTE_ONLY)



def breezy_job(jid, published="2026-12-01T10:00:00.000Z", **location):
    return {"id": jid, "friendly_id": f"{jid}-software-engineer", "name": "Software Engineer (Full-Stack)",
            "url": f"https://captainbook.breezy.hr/p/{jid}-software-engineer", "published_date": published,
            "type": {"id": "fullTime", "name": "Full-Time"},
            "location": location or {"name": "Naxos Island, GR", "is_remote": True}, "salary": "",
            "company": {"name": "CaptainBook"}}


def ld_page(description):
    return ('<script type="application/ld+json">{"@type": "JobPosting", "description": %s}</script>'
            % json.dumps(description))


class BoardsTest(Base):
    def found(self, company, site, slug):
        self.company(company)
        key = ats.company_key(company)
        for s in SITES:
            self.store.save_ats_probe(AtsProbe(key, company, s, slug, "found" if s == site else "missing", TODAY))

    def test_breezy_takes_text_from_the_posting_page(self):
        self.found("CaptainBook", "breezy", "captainbook")
        ctx, _ = self.ctx({url("breezy", "captainbook"): [breezy_job("52b9")],
                           "https://captainbook.breezy.hr/p/52b9-software-engineer":
                               ld_page("<p>work from anywhere in the world</p>")})
        v = next(ats.fetch(ctx))
        self.assertEqual((v.source, v.company, v.location), ("breezy", "CaptainBook", "Naxos Island, GR · remote"))
        self.assertIn("work from anywhere in the world", v.description)
        self.assertEqual((v.source_id, v.url, v.title, v.employment, v.posted_at),
                         ("52b9", "https://captainbook.breezy.hr/p/52b9-software-engineer",
                          "Software Engineer (Full-Stack)", "Full-Time", "2026-12-01"))

    def test_breezy_remote_details_label_is_kept(self):
        self.found("CaptainBook", "breezy", "captainbook")
        job = breezy_job("52b9", name="Manila, PH", is_remote=True,
                         remote_details={"value": "remote", "label": "Fully remote, no location restrictions"})
        ctx, _ = self.ctx({url("breezy", "captainbook"): [job],
                           "https://captainbook.breezy.hr/p/52b9-software-engineer": ld_page("<p>PHP</p>")})
        self.assertEqual(next(ats.fetch(ctx)).location,
                         "Manila, PH · remote · Fully remote, no location restrictions")

    def test_breezy_old_or_known_postings_open_no_page(self):
        self.found("CaptainBook", "breezy", "captainbook")
        self.store.add(Vacancy(source="breezy", source_id="known", url="u", title="t"), "ready", "", NOW)
        jobs = [breezy_job("old", published="2021-11-20T10:00:00.000Z"), breezy_job("known")]
        ctx, http = self.ctx({url("breezy", "captainbook"): jobs})
        self.assertEqual(list(ats.fetch(ctx)), [])
        self.assertEqual(http.calls, [url("breezy", "captainbook")])

    def test_breezy_page_without_posting_markup_takes_the_description_block(self):
        # Boldare's "Java Developer" page, December 2026: no JSON-LD, the text is in div.description
        self.found("Boldare", "breezy", "boldare")
        page = ('<div class="container position-description"><div class="description"><p><strong>Salary range</strong></p>'
                '<div><p>PHP is a plus</p></div></div><div class="apply">Apply</div></div>')
        ctx, _ = self.ctx({url("breezy", "boldare"): [breezy_job("7d3b")],
                           "https://captainbook.breezy.hr/p/7d3b-software-engineer": page})
        self.assertEqual(next(ats.fetch(ctx)).description, "Salary range\nPHP is a plus")

    def test_breezy_failed_page_skips_the_posting_and_reports(self):
        self.found("CaptainBook", "breezy", "captainbook")
        ctx, _ = self.ctx({url("breezy", "captainbook"): [breezy_job("first"), breezy_job("second")],
                           "https://captainbook.breezy.hr/p/second-software-engineer": ld_page("<p>PHP</p>")})
        got = []
        with self.assertRaises(HttpError) as err:
            for v in ats.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["second"])
        self.assertIn("hiring sites did not answer: 1", str(err.exception))

    def test_greenhouse_unescapes_content(self):
        ctx, _ = self.ctx({})
        v = ats.PARSERS["greenhouse"]({"jobs": [{"id": 1, "title": "PHP Dev", "absolute_url": "https://x/1",
            "location": {"name": "Remote"}, "first_published": "2026-12-16T04:49:42-05:00",
            "content": "&lt;p&gt;PHP &amp;amp; Laravel&lt;/p&gt;"}]}, "Acme", ctx)[0][0]
        self.assertEqual(v.description, "PHP & Laravel")
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.company, v.location, v.posted_at),
                         ("greenhouse", "1", "https://x/1", "PHP Dev", "Acme", "Remote", "2026-12-16"))

    def test_lever_board_uses_the_lever_parser(self):
        ctx, _ = self.ctx({})
        job = {"id": "l1", "text": "PHP Dev", "hostedUrl": "https://jobs.lever.co/acme/l1", "createdAt": 1797595261000,
               "categories": {"location": "Remote"}, "descriptionPlain": "PHP"}
        v = ats.PARSERS["lever"]([job], "Acme", ctx)[0][0]
        self.assertEqual((v.source, v.company, v.title, v.posted_at), ("lever", "Acme", "PHP Dev", "2026-12-18"))

    def test_ashby_skips_unlisted(self):
        ctx, _ = self.ctx({})
        listed = {"id": "a1", "title": "PHP Dev", "jobUrl": "https://jobs.ashbyhq.com/acme/a1", "location": "Remote",
                  "workplaceType": "Remote", "employmentType": "FullTime", "publishedAt": "2026-12-10T17:12:35.753+00:00",
                  "descriptionPlain": "PHP and Laravel", "isListed": True}
        hidden = {**listed, "id": "a2", "isListed": False}
        got = ats.PARSERS["ashby"]({"jobs": [listed, hidden]}, "Acme", ctx)[0]
        self.assertEqual([v.source_id for v in got], ["a1"])
        self.assertEqual((got[0].source, got[0].location, got[0].employment, got[0].description, got[0].posted_at),
                         ("ashby", "Remote · Remote", "FullTime", "PHP and Laravel", "2026-12-10"))

    def test_ashby_falls_back_to_html(self):
        ctx, _ = self.ctx({})
        job = {"id": "a1", "title": "PHP Dev", "jobUrl": "u", "descriptionHtml": "<p>PHP</p>"}
        self.assertEqual(ats.PARSERS["ashby"]({"jobs": [job]}, "Acme", ctx)[0][0].description, "PHP")

    def test_recruitee_date(self):
        ctx, _ = self.ctx({})
        offer = {"id": 7, "title": "PHP Dev", "careers_url": "https://careers.acme.com/o/php-dev", "location": "Remote job",
                 "remote": True, "employment_type_code": "fulltime_permanent", "published_at": "2026-11-24 12:11:45 UTC",
                 "description": "<p>PHP</p>", "requirements": "<p>Laravel</p>"}
        v = ats.PARSERS["recruitee"]({"offers": [offer]}, "Acme", ctx)[0][0]
        self.assertEqual(v.posted_at, "2026-11-24")
        self.assertEqual((v.source, v.source_id, v.url, v.location, v.employment, v.description),
                         ("recruitee", "7", "https://careers.acme.com/o/php-dev", "Remote job · remote",
                          "fulltime_permanent", "PHP\nLaravel"))

    def test_company_name_comes_from_the_store_for_dedupe(self):
        self.found("Acme Corp", "lever", "acme")
        job = {"id": "l1", "text": "PHP Dev", "hostedUrl": "https://jobs.lever.co/acme/l1", "createdAt": 1797595261000,
               "categories": {"location": "Remote"}, "descriptionPlain": "PHP"}
        ctx, _ = self.ctx({url("lever", "acme"): [job]})
        self.assertEqual([v.company for v in ats.fetch(ctx)], ["Acme Corp"])

    def test_sites_are_read_side_by_side_and_answers_keep_the_order(self):
        self.found("Acme", "greenhouse", "acme")
        self.found("Zeta", "lever", "zeta")
        lever_asked = threading.Event()
        ctx, http = self.ctx({})
        green = {"jobs": [{"id": 1, "title": "PHP Dev", "absolute_url": "u"}]}
        job = {"id": "l1", "text": "PHP Dev", "hostedUrl": "u", "createdAt": 1797595261000, "descriptionPlain": "PHP"}

        def get_json(address):
            if "greenhouse" in address:  # answers only once the other site has been asked
                self.assertTrue(lever_asked.wait(5))
                return green
            lever_asked.set()
            return [job]
        http.get_json = get_json
        self.assertEqual([v.source for v in ats.fetch(ctx)], ["greenhouse", "lever"])

    def test_probed_board_postings_are_yielded_at_once(self):
        self.company("Acme")
        job = {"id": "l1", "text": "PHP Dev", "hostedUrl": "https://jobs.lever.co/acme/l1", "createdAt": 1797595261000,
               "categories": {"location": "Remote"}, "descriptionPlain": "PHP"}
        ctx, _ = self.ctx(self.all_missing("acme", **{url("lever", "acme"): [job]}))
        self.assertEqual([(v.source, v.source_id) for v in ats.fetch(ctx)], [("lever", "l1")])


if __name__ == "__main__":
    unittest.main()
