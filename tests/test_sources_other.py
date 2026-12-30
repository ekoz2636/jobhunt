import unittest

from jobhunt.http import HttpError
from jobhunt.sources import REMOTE_ONLY, SOURCES, FetchContext
from jobhunt.sources import hn, larajobs, rss
from jobhunt.prefilter import mentions_php
from tests.fakes import FakeHttp

ROW = ('<a class="job-row direct" style="--pill-bg:#f1efed" href="/jobs/mailerlite-engineering-manager-8364">'
       '<span class="job-role"><span class="role-copy"><span class="job-title">Engineering Manager</span>'
       '<span class="job-meta">MailerLite · Contract · Full-time<!-- --> <span class="featured-pill">Featured</span></span>'
       '</span></span><span class="job-location"><span class="job-workplace">Remote</span>'
       '<span class="job-remote-countries">Remote applicants: Andorra · Albania<!-- --> +48 more</span></span>'
       '<span class="job-salary"><span class="salary-amount">€80k–100k</span><span class="salary-period"> <!-- -->/ yr</span></span>'
       '<time class="job-age" dateTime="2026-12-04" title="Originally posted 2026-12-04">1w</time></a>')
LIST_HTML = f"<html><body>{ROW}</body></html>"

LARA_PAGE = (
    '<main id="main" class="detail-shell"><a class="back-link" href="/">\u2190 All Laravel jobs</a>'
    '<div class="detail-hero"><span>Via linkedin.com</span><h1>SEO Associate</h1>'
    '<p class="detail-company">Acme Pvt Ltd</p><div class="detail-tags"><span>On-site</span></div></div>'
    '<div class="detail-grid"><div><div class="job-description"><h2>About the job</h2>'
    '<p>We are looking for an SEO Associate.</p><div><ul><li>Keyword research</li></ul></div></div>'
    '<div class="detail-bottom"><h2>Interested in this role?</h2>'
    '<a class="button-primary" href="/jobs/acme-seo-associate-9680/apply">Apply for this job</a></div></div>'
    '<aside class="detail-aside"><dl><dt>Location</dt><dd>Vadodara, India</dd></dl>'
    '<div class="detail-stack"><span class="filter-label">Skills</span><div class="detail-tags">'
    '<a class="tag" href="/laravel-php-jobs">Laravel PHP</a></div></div></aside></div></main>')


def lara_row(slug: str, date: str = "2026-12-10", classes: str = "job-row imported",
             workplace: str | None = None) -> str:
    place = "" if workplace is None else f'<span class="job-location"><span class="job-workplace">{workplace}</span></span>'
    return (f'<a class="{classes}" href="/jobs/{slug}"><span class="job-title">T {slug}</span>'
            f'<span class="job-meta">Co {slug}</span>{place}<time class="job-age" dateTime="{date}">1d</time></a>')


def lara_detail(slug: str) -> str:
    return (f'<main id="main"><div class="job-description"><p>Body {slug}</p>'
            f'<a class="button-primary" href="/jobs/{slug}/apply">Apply</a></div></main>')


def lara_ctx(slugs: list[str], failing: set[str] = frozenset(), known: set[str] = frozenset(),
             cutoff: str = "2026-11-15"):
    pages = {"https://larajobs.com/": "".join(lara_row(s) for s in slugs)}
    for s in slugs:
        if s not in failing:
            pages[f"https://larajobs.com/jobs/{s}"] = lara_detail(s)
    http = FakeHttp(pages)
    return http, FetchContext(http, cutoff, lambda src, sid: sid in {f"/jobs/{k}" for k in known})


class LaraJobsTests(unittest.TestCase):
    def test_parse_list(self):
        v = larajobs.parse_list(LIST_HTML)[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.employment, v.location, v.salary, v.posted_at),
            ("larajobs", "/jobs/mailerlite-engineering-manager-8364",
             "https://larajobs.com/jobs/mailerlite-engineering-manager-8364", "Engineering Manager", "MailerLite",
             "Contract, Full-time", "Remote; Remote applicants: Andorra · Albania +48 more", "€80k–100k / yr",
             "2026-12-04"))

    def test_parse_list_matches_job_row_class_token(self):
        rows = "".join(lara_row(s, classes=c) for s, c in [
            ("a", "job-row direct is-featured"), ("b", "job-row imported"), ("c", "job-rowx"), ("d", "other")])
        self.assertEqual([v.source_id for v in larajobs.parse_list(rows)], ["/jobs/a", "/jobs/b"])

    def test_parse_list_missing_parts_leave_no_separators(self):
        html = ('<a class="job-row" href="/jobs/x"><span class="job-title">T</span>'
                '<span class="job-location"><span class="job-workplace">Remote</span></span>'
                '<span class="job-salary"><span class="salary-amount">$5k</span></span></a>'
                '<a class="job-row" href="/jobs/y"><span class="job-title">U</span>'
                '<span class="job-remote-countries">EU</span>'
                '<span class="salary-period">/ yr</span></a>')
        x, y = larajobs.parse_list(html)
        self.assertEqual((x.company, x.employment, x.location, x.salary, x.posted_at), ("", "", "Remote", "$5k", ""))
        self.assertEqual((y.location, y.salary), ("EU", "/ yr"))

    def test_parse_list_keeps_apply_rows_with_href_before_class(self):
        apply_row = ('<a href="/jobs/v3-1-acme-engineer/apply" class="job-row direct" rel="nofollow">'
                     '<span class="job-role"><span class="company-logo is-placeholder"><svg><path d="M4"></path></svg></span>'
                     '<span class="role-copy"><span class="job-title">Lead Engineer</span>'
                     '<span class="job-meta">Acme Law · Full-time</span></span></span>'
                     '<span class="job-location"><span>Office: <!-- -->London (Hybrid)</span></span>'
                     '<span class="job-salary"><span class="muted">—</span></span>'
                     '<time class="job-age" dateTime="2026-11-24">3w</time></a>')
        ordinary, apply_ = larajobs.parse_list(ROW + apply_row)
        self.assertEqual(ordinary.source_id, "/jobs/mailerlite-engineering-manager-8364")
        self.assertEqual(
            (apply_.source_id, apply_.url, apply_.title, apply_.company, apply_.employment, apply_.location,
             apply_.salary, apply_.posted_at),
            ("/jobs/v3-1-acme-engineer/apply", "https://larajobs.com/jobs/v3-1-acme-engineer/apply",
             "Lead Engineer", "Acme Law", "Full-time", "", "", "2026-11-24"))

    def test_parse_list_featured_pill_text_excluded(self):
        v = larajobs.parse_list(LIST_HTML)[0]
        self.assertNotIn("Featured", v.company + v.employment)

    def test_parse_list_wrong_shape(self):
        self.assertEqual(larajobs.parse_list(""), [])
        self.assertEqual(larajobs.parse_list("<html>no rows</html>"), [])

    def test_parse_detail(self):
        text, apply = larajobs.parse_detail(
            '<header>nav</header><main id="main" class="detail-shell"><div class="job-description"><h1>Engineering '
            'Manager</h1><p>Laravel team</p></div><a class="button-primary" href="/jobs/x-1/apply" rel="nofollow">'
            'Apply</a></main><footer>f</footer>')
        self.assertIn("Laravel team", text)
        self.assertNotIn("nav", text)
        self.assertEqual(apply, "https://larajobs.com/jobs/x-1/apply")

    def test_parse_detail_without_apply_link(self):
        text, apply = larajobs.parse_detail(
            '<main id="main"><div class="job-description"><p>Body</p></div>'
            '<a class="button-primary" href="/jobs/x/save">Save</a></main>')
        self.assertEqual((text, apply), ("Body", ""))

    def test_parse_detail_page_without_description_element_is_an_error(self):
        for html in ("<p>nothing</p>", "", "<html><body>Just a moment...</body></html>",
                     '<main id="main"><h1>Title</h1><p>Text</p></main>'):
            with self.subTest(html=html), self.assertRaises(larajobs.DetailError):
                larajobs.parse_detail(html)

    def test_detail_error_is_a_value_error(self):
        self.assertTrue(issubclass(larajobs.DetailError, ValueError))

    def test_parse_detail_unclosed_description_element_is_an_error(self):
        with self.assertRaises(larajobs.DetailError):
            larajobs.parse_detail('<main id="main"><div class="job-description"><p>Cut off here')

    def test_parse_detail_closed_empty_description_is_empty_text(self):
        self.assertEqual(larajobs.parse_detail('<main><div class="job-description"></div></main>'), ("", ""))

    def test_parse_detail_takes_only_the_posting_text(self):
        text, apply = larajobs.parse_detail(LARA_PAGE)
        for wanted in ("We are looking for an SEO Associate", "Keyword research"):
            self.assertIn(wanted, text)
        for chrome in ("All Laravel jobs", "Laravel PHP", "Interested in this role", "Vadodara", "Via linkedin.com"):
            self.assertNotIn(chrome, text)
        self.assertEqual(apply, "https://larajobs.com/jobs/acme-seo-associate-9680/apply")
        self.assertFalse(mentions_php(text))

    def test_fetch_yields_with_details(self):
        _, ctx = lara_ctx(["a", "b"])
        got = list(larajobs.fetch(ctx))
        self.assertEqual([(v.source_id, v.description, v.apply_url) for v in got],
                         [("/jobs/a", "Body a\nApply", "https://larajobs.com/jobs/a/apply"),
                          ("/jobs/b", "Body b\nApply", "https://larajobs.com/jobs/b/apply")])

    def test_fetch_skips_known_and_old_rows(self):
        pages = {"https://larajobs.com/": lara_row("known") + lara_row("old", "2026-10-01") + lara_row("new")
                 + lara_row("new"),
                 "https://larajobs.com/jobs/new": lara_detail("new")}
        http = FakeHttp(pages)
        ctx = FetchContext(http, "2026-11-15", lambda src, sid: (src, sid) == ("larajobs", "/jobs/known"))
        got = list(larajobs.fetch(ctx))
        self.assertEqual([v.source_id for v in got], ["/jobs/new"])
        self.assertEqual(http.calls, ["https://larajobs.com/", "https://larajobs.com/jobs/new"])

    def test_fetch_apply_row_needs_no_detail_page(self):
        pages = {"https://larajobs.com/": lara_row("x/apply") + lara_row("b"),
                 "https://larajobs.com/jobs/b": lara_detail("b")}
        http = FakeHttp(pages)
        got = list(larajobs.fetch(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual([(v.source_id, v.description, v.apply_url) for v in got],
                         [("/jobs/x/apply", "", "https://larajobs.com/jobs/x/apply"),
                          ("/jobs/b", "Body b\nApply", "https://larajobs.com/jobs/b/apply")])
        self.assertEqual(http.calls, ["https://larajobs.com/", "https://larajobs.com/jobs/b"])

    def test_fetch_skips_onsite_and_hybrid_rows(self):
        labels = {"a": "On-site", "b": "Hybrid", "c": "Hybrid / Remote", "d": "Remote", "e": None}
        pages = {"https://larajobs.com/": "".join(lara_row(k, workplace=v) for k, v in labels.items())}
        pages.update({f"https://larajobs.com/jobs/{k}": lara_detail(k) for k in "cde"})
        http = FakeHttp(pages)
        got = list(larajobs.fetch(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual([v.source_id for v in got], ["/jobs/c", "/jobs/d", "/jobs/e"])
        self.assertEqual(http.calls, ["https://larajobs.com/"] + [f"https://larajobs.com/jobs/{k}" for k in "cde"])
        self.assertEqual(len(larajobs.parse_list(pages["https://larajobs.com/"])), 5)

    def test_fetch_workplace_comparison_ignores_case_spaces_and_hyphens(self):
        rows = {"a": "on site", "b": "HYBRID", "c": "Onsite", "d": "Remote; Remote applicants: India",
                "e/apply": "On-site"}
        pages = {"https://larajobs.com/": "".join(lara_row(k, workplace=v) for k, v in rows.items()),
                 "https://larajobs.com/jobs/d": lara_detail("d")}
        http = FakeHttp(pages)
        got = list(larajobs.fetch(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual([v.source_id for v in got], ["/jobs/d"])
        self.assertEqual(http.calls, ["https://larajobs.com/", "https://larajobs.com/jobs/d"])

    def test_fetch_skips_known_and_old_apply_rows(self):
        pages = {"https://larajobs.com/": lara_row("k/apply") + lara_row("o/apply", "2026-10-01")}
        http = FakeHttp(pages)
        ctx = FetchContext(http, "2026-11-15", lambda src, sid: sid == "/jobs/k/apply")
        self.assertEqual(list(larajobs.fetch(ctx)), [])
        self.assertEqual(http.calls, ["https://larajobs.com/"])

    def test_apply_rows_do_not_touch_failure_counter(self):
        pages = {"https://larajobs.com/": lara_row("a") + lara_row("b") + lara_row("x/apply") + lara_row("c")
                 + lara_row("d")}
        http = FakeHttp(pages)  # every detail page fails
        with self.assertRaises(HttpError):
            list(larajobs.fetch(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual(len(http.calls), 4)  # list + a + b + c: the apply row neither reset nor added

    def test_fetch_list_error_propagates(self):
        ctx = FetchContext(FakeHttp({}), "2026-11-15", lambda *_: False)
        with self.assertRaises(HttpError):
            list(larajobs.fetch(ctx))

    def test_single_detail_failure_drops_that_vacancy(self):
        _, ctx = lara_ctx(["a", "b", "c"], failing={"b"})
        self.assertEqual([v.source_id for v in larajobs.fetch(ctx)], ["/jobs/a", "/jobs/c"])

    def test_three_consecutive_detail_failures_raise(self):
        http, ctx = lara_ctx(["a", "b", "c", "d", "e"], failing={"b", "c", "d"})
        got = []
        with self.assertRaises(HttpError):
            for v in larajobs.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["/jobs/a"])
        self.assertNotIn("https://larajobs.com/jobs/e", http.calls)
        self.assertEqual(len(http.calls), 5)  # list + a + b + c + d

    def test_unreadable_page_between_good_ones_is_skipped(self):
        http, ctx = lara_ctx(["a", "b", "c"])
        http.responses["https://larajobs.com/jobs/b"] = "<html><body>Just a moment...</body></html>"
        self.assertEqual([v.source_id for v in larajobs.fetch(ctx)], ["/jobs/a", "/jobs/c"])

    def test_three_unreadable_pages_in_a_row_raise(self):
        http, ctx = lara_ctx(["a", "b", "c", "d", "e"])
        for k in "bcd":
            http.responses[f"https://larajobs.com/jobs/{k}"] = "<html>Just a moment...</html>"
        got = []
        with self.assertRaises(larajobs.DetailError):
            for v in larajobs.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["/jobs/a"])
        self.assertNotIn("https://larajobs.com/jobs/e", http.calls)

    def test_unreadable_and_failed_pages_count_together_and_success_resets(self):
        http, ctx = lara_ctx(["a", "b", "c", "d", "e"], failing={"a", "c"})
        http.responses["https://larajobs.com/jobs/b"] = "<html></html>"
        http.responses["https://larajobs.com/jobs/d"] = "<html></html>"
        # a: http fail, b: unreadable, c: http fail -> third failure in a row
        with self.assertRaises((HttpError, larajobs.DetailError)):
            list(larajobs.fetch(ctx))
        self.assertNotIn("https://larajobs.com/jobs/d", http.calls)

    def test_list_page_without_rows_is_an_error(self):
        ctx = FetchContext(FakeHttp({"https://larajobs.com/": "<html>maintenance</html>"}), "2026-11-15",
                           lambda *_: False)
        with self.assertRaisesRegex(ValueError, "no job rows on the list page"):
            list(larajobs.fetch(ctx))

    def test_failures_reset_by_success(self):
        _, ctx = lara_ctx(["a", "b", "c", "d", "e"], failing={"a", "b", "d", "e"})
        self.assertEqual([v.source_id for v in larajobs.fetch(ctx)], ["/jobs/c"])


def hn_hit(oid, parent, story=9, text="Acme | PHP", created="2026-12-04T16:53:58Z"):
    hit = {"objectID": oid, "parent_id": parent, "story_id": story, "created_at": created}
    if text is not None:
        hit["comment_text"] = text
    return hit


THREADS_URL = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=6"


def comments_url(story, q):
    return f"https://hn.algolia.com/api/v1/search?tags=comment,story_{story}&query={q}&hitsPerPage=100"


class HnTests(unittest.TestCase):
    def test_parse_threads_takes_two_hiring_threads(self):
        hits = [{"objectID": "3", "title": "Ask HN: Who is hiring? (December 2026)"},
                {"objectID": "2", "title": "Ask HN: Who wants to be hired? (December 2026)"},
                {"objectID": "1", "title": "Ask HN: Who is hiring? (November 2026)"},
                {"objectID": "0", "title": "Ask HN: Who is hiring? (October 2026)"}]
        self.assertEqual(hn.parse_threads({"hits": hits}), ["3", "1"])

    def test_parse_threads_wrong_shape(self):
        for payload in (None, [], {}, {"hits": None}, {"hits": "x"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                hn.parse_threads(payload)

    def test_parse_threads_right_shape_without_threads_is_empty(self):
        for payload in ({"hits": []}, {"hits": ["x", {"objectID": "1"}]}):
            self.assertEqual(hn.parse_threads(payload), [])

    def test_parse_comments_keeps_top_level_only(self):
        hits = [{"objectID": "1", "parent_id": 9, "story_id": 9, "created_at": "2026-12-04T16:53:58Z",
                 "comment_text": "Acme | Senior PHP Engineer | REMOTE<p>jobs@acme.example"},
                {"objectID": "2", "parent_id": 1, "story_id": 9, "created_at": "2026-12-04T17:00:00Z",
                 "comment_text": "reply about php"}]
        got = hn.parse_comments({"hits": hits})
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0].source, got[0].source_id, got[0].url, got[0].company, got[0].title,
                          got[0].posted_at),
                         ("hn", "1", "https://news.ycombinator.com/item?id=1", "Acme",
                          "Acme | Senior PHP Engineer | REMOTE", "2026-12-04"))
        self.assertIn("jobs@acme.example", got[0].description)

    def test_parse_comments_skips_missing_text_and_handles_no_pipe(self):
        hits = [hn_hit("1", 9, text=None), hn_hit("2", 9, text=None), hn_hit("3", 9, text="x" * 200),
                hn_hit("4", None, story=None, text="orphan")]
        hits[1]["comment_text"] = None
        got = hn.parse_comments({"hits": hits})
        self.assertEqual([v.source_id for v in got], ["3"])
        self.assertEqual((got[0].company, len(got[0].title)), ("", 120))

    def test_parse_comments_wrong_shape(self):
        for payload in (None, [], {}, {"hits": "x"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                hn.parse_comments(payload)
        self.assertEqual(hn.parse_comments({"hits": []}), [])

    def test_fetch(self):
        threads = {"hits": [{"objectID": "9", "title": "Ask HN: Who is hiring? (X)"},
                            {"objectID": "8", "title": "Ask HN: Who is hiring? (Y)"}]}
        responses = {THREADS_URL: threads}
        for story in (9, 8):
            for q in hn.QUERIES:
                responses[comments_url(story, q)] = {"hits": []}
        responses[comments_url(9, "php")] = {"hits": [hn_hit("1", 9), hn_hit("2", 9, created="2026-10-01T00:00:00Z")]}
        responses[comments_url(9, "laravel")] = {"hits": [hn_hit("1", 9)]}
        http = FakeHttp(responses)
        got = list(hn.fetch(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual([v.source_id for v in got], ["1"])
        self.assertEqual(http.calls, [THREADS_URL] + [comments_url(s, q) for s in (9, 8)
                                                      for q in hn.QUERIES])

    def test_fetch_threads_error_propagates(self):
        with self.assertRaises(HttpError):
            list(hn.fetch(FetchContext(FakeHttp({}), "2026-11-15", lambda *_: False)))


WWR_XML = """<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss">
<channel><title>x</title>
<item><media:content url="u"/><title>Formidable: General Counsel</title><region>Anywhere</region><country>US</country>
<skills>PHP</skills><skills>Go</skills><category>Legal</category><type>Full-Time</type>
<description>&lt;p&gt;Hello &amp;amp; bye&lt;/p&gt;</description><pubDate>Fri, 04 Dec 2026 10:00:00 +0000</pubDate>
<guid>https://wwr.example/1</guid><link>https://wwr.example/1?x</link></item>
<item><title>No colon here</title><link>https://wwr.example/2</link><country></country></item>
</channel></rss>"""

JOBSPRESSO_XML = """<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
xmlns:job_listing="https://jobspresso.co"><channel>
<item><title>Staff PHP</title><link>https://jp.example/job/1/</link><guid>https://jp.example/job/1/</guid>
<pubDate>Mon, 14 Dec 2026 05:23:05 +0000</pubDate><description>short</description>
<content:encoded><![CDATA[<p>Full <b>text</b></p>]]></content:encoded>
<job_listing:company>Apryse</job_listing:company><job_listing:location>Europe</job_listing:location>
<job_listing:job_type>Engineer, Security</job_listing:job_type>
<job_listing:job_category>Full Time</job_listing:job_category>
<job_listing:salary>US$137k - US$171k</job_listing:salary></item>
<item><title>Plain</title><link>https://jp.example/job/2/</link><description>only desc</description></item>
</channel></rss>"""


class RssTests(unittest.TestCase):
    def test_parse_rss_strips_namespaces(self):
        items = rss.parse_rss(JOBSPRESSO_XML)
        self.assertEqual(items[0]["encoded"], "<p>Full <b>text</b></p>")
        self.assertEqual((items[0]["company"], items[0]["job_type"]), ("Apryse", "Engineer, Security"))

    def test_parse_rss_joins_repeats_and_skips_empty(self):
        item = rss.parse_rss(WWR_XML)[0]
        self.assertEqual(item["skills"], "PHP, Go")
        self.assertNotIn("content", item)
        self.assertNotIn("country", rss.parse_rss(WWR_XML)[1])

    def test_parse_rss_bad_input(self):
        evil = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "x">]><rss><channel><item><title>&a;</title></item></channel></rss>'
        for xml in ("not xml", "", evil):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                rss.parse_rss(xml)

    def test_parse_rss_without_items_is_empty(self):
        self.assertEqual(rss.parse_rss("<rss><channel></channel></rss>"), [])

    def test_wwr_splits_company_from_title(self):
        http = FakeHttp({"https://weworkremotely.com/remote-jobs.rss": WWR_XML})
        got = list(rss.fetch_wwr(FetchContext(http, "2026-11-15", lambda *_: False)))
        v = got[0]
        self.assertEqual((v.source, v.source_id, v.url, v.company, v.title, v.location, v.employment, v.tags,
                          v.description, v.posted_at),
                         ("wwr", "https://wwr.example/1", "https://wwr.example/1?x", "Formidable",
                          "General Counsel", "Anywhere, US", "Full-Time", "PHP, Go, Legal", "Hello & bye",
                          "2026-12-04"))
        self.assertEqual((got[1].title, got[1].company, got[1].source_id, got[1].location),
                         ("No colon here", "", "https://wwr.example/2", ""))

    def test_wwr_drops_old_and_propagates_error(self):
        http = FakeHttp({"https://weworkremotely.com/remote-jobs.rss": WWR_XML})
        self.assertEqual(list(rss.fetch_wwr(FetchContext(http, "2027-01-01", lambda *_: False)))[0].title,
                         "No colon here")
        with self.assertRaises(HttpError):
            list(rss.fetch_wwr(FetchContext(FakeHttp({}), "2026-11-15", lambda *_: False)))

    def test_jobspresso_maps_listing_fields(self):
        base = "https://jobspresso.co/?feed=job_feed&search_keywords={}"
        *first, last = rss.JOBSPRESSO_QUERIES
        http = FakeHttp({**{base.format(q): JOBSPRESSO_XML for q in first}, base.format(last): JOBSPRESSO_XML})
        got = list(rss.fetch_jobspresso(FetchContext(http, "2026-11-15", lambda *_: False)))
        self.assertEqual([v.source_id for v in got], ["https://jp.example/job/1/", "https://jp.example/job/2/"])
        v = got[0]
        self.assertEqual((v.source, v.title, v.company, v.location, v.employment, v.tags, v.salary, v.description,
                          v.posted_at, v.url),
                         ("jobspresso", "Staff PHP", "Apryse", "Europe", "Full Time", "Engineer, Security",
                          "US$137k - US$171k", "Full text", "2026-12-14", "https://jp.example/job/1/"))
        self.assertEqual((got[1].description, got[1].company, got[1].posted_at, got[1].salary, got[1].employment,
                          got[1].tags), ("only desc", "", "", "", "", ""))
        self.assertEqual(len(http.calls), len(rss.JOBSPRESSO_QUERIES))

    def test_jobspresso_feed_that_is_not_xml_is_an_error_after_the_good_ones_are_yielded(self):
        base = "https://jobspresso.co/?feed=job_feed&search_keywords={}"
        *first, last = rss.JOBSPRESSO_QUERIES
        http = FakeHttp({**{base.format(q): JOBSPRESSO_XML for q in first}, base.format(last): "garbage"})
        got = []
        with self.assertRaises(ValueError):
            for v in rss.fetch_jobspresso(FetchContext(http, "2026-11-15", lambda *_: False)):
                got.append(v.source_id)
        self.assertEqual(got, ["https://jp.example/job/1/", "https://jp.example/job/2/"])


class RegistryTests(unittest.TestCase):
    def test_registry_is_complete(self):
        self.assertEqual(set(SOURCES), {"himalayas", "hn", "larajobs", "jobicy", "workingnomads", "wwr",
                                        "jobspresso", "remoteok", "remotive", "workable", "getonbrd",
                                        "jobgether", "arbeitnow", "landingjobs", "getmatch",
                                        "remotefirstjobs", "djinni", "wpjobs", "telegram", "habr", "hnjobs", "ats"})

    def test_remote_only_boards(self):
        self.assertEqual(REMOTE_ONLY, frozenset({"himalayas", "jobicy", "workingnomads", "remoteok", "remotive",
                                                 "wwr", "jobspresso", "workable", "jobgether",
                                                 "remotefirstjobs"}))
        self.assertLessEqual(REMOTE_ONLY, set(SOURCES))


if __name__ == "__main__":
    unittest.main()
