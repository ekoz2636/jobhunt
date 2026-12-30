import unittest

from jobhunt.http import HttpError
from jobhunt.sources import REMOTE_ONLY, SOURCES, djinni, remotefirstjobs, wpjobs
from jobhunt.sources._common import raise_if_failed
from tests.test_sources_json import make_ctx


def rss(*items: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" '
            'xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>' + "".join(items) + "</channel></rss>")


def rfj_item(guid: str, title: str = "Senior PHP Backend Engineer at CoinsPaid",
             date: str = "Thu, 17 Dec 2026 23:43:20 +0000") -> str:
    return (f"<item><title>{title}</title><link>https://remotefirstjobs.com/companies/x/jobs/{guid}</link>"
            f"<description>Short teaser…</description><guid>{guid}</guid><pubDate>{date}</pubDate></item>")


def rfj_page(body: str) -> str:
    return (f'<aside>18 open positions</aside><article class="prose prose-lg"><h2 class="text-3xl">Job Description</h2>'
            f"{body}</article><footer>Post a Job</footer>")


DJINNI_XML = rss(
    "<item><title>Senior PHP Developer (Yii2 / DevOps)</title><link>https://djinni.co/jobs/862685-senior-php/</link>"
    "<description>&lt;p&gt;Yii2 &amp;amp; PHP 8&lt;/p&gt;</description><pubDate>Wed, 16 Dec 2026 10:18:17 +0200</pubDate>"
    "<guid>https://djinni.co/jobs/862685-senior-php/</guid><category>PHP</category><category></category></item>")

WP_XML = rss(
    "<item><title>WordPress Developer</title><link>https://jobs.wordpress.net/job/wordpress-developer/</link>"
    "<pubDate>Fri, 18 Dec 2026 06:30:38 +0000</pubDate><guid>https://jobs.wordpress.net/?post_type=job&amp;p=65056</guid>"
    "<description>We are looking for […]</description>"
    "<content:encoded>&lt;p&gt;Full text&lt;/p&gt;</content:encoded></item>")


class RaiseIfFailedTest(unittest.TestCase):
    def test_nothing_failed_is_silent(self):
        raise_if_failed(0, "x")

    def test_failures_raise_with_the_count(self):
        with self.assertRaises(HttpError) as err:
            raise_if_failed(2, "не открылись страницы вакансий")
        self.assertEqual(str(err.exception), "не открылись страницы вакансий: 2")


def rfj_feeds(feed):
    """The same feed for every query of the source."""
    return {remotefirstjobs.URL.format(feed=name): feed for name in remotefirstjobs.FEEDS}


class RemoteFirstJobsTest(unittest.TestCase):
    def test_remotefirstjobs_title_and_company_split_on_the_last_at(self):
        v = remotefirstjobs.parse_item({"title": "Head of Data at Scale at Brevo", "guid": "g1",
                                        "link": "https://remotefirstjobs.com/companies/brevo/jobs/x-1",
                                        "pubDate": "Thu, 17 Dec 2026 23:43:20 +0000"})
        self.assertEqual((v.title, v.company), ("Head of Data at Scale", "Brevo"))
        self.assertEqual((v.source, v.source_id, v.url, v.posted_at),
                         ("remotefirstjobs", "g1", "https://remotefirstjobs.com/companies/brevo/jobs/x-1", "2026-12-17"))

    def test_remotefirstjobs_title_without_company(self):
        v = remotefirstjobs.parse_item({"title": "PHP Engineer", "guid": "g2", "link": "l"})
        self.assertEqual((v.title, v.company), ("PHP Engineer", ""))

    def test_remotefirstjobs_page_text_is_the_article_without_heading(self):
        page = '<aside>18 open positions</aside><article class="prose"><h2>Job Description</h2><p>PHP and MySQL</p></article>'
        self.assertEqual(remotefirstjobs.page_text(page), "PHP and MySQL")

    def test_remotefirstjobs_page_without_article_is_empty(self):
        self.assertEqual(remotefirstjobs.page_text("<p>nothing</p>"), "")

    def test_remotefirstjobs_known_or_old_items_open_no_page(self):
        feed = rss(rfj_item("known"), rfj_item("old", date="Mon, 02 Mar 2026 10:00:00 +0000"), rfj_item("new"))
        new_link = "https://remotefirstjobs.com/companies/x/jobs/new"
        ctx, http = make_ctx({**rfj_feeds(feed), new_link: rfj_page("<p>PHP</p>")},
                             is_known=lambda source, sid: sid == "known")
        got = list(remotefirstjobs.fetch(ctx))
        self.assertEqual([u for u in http.calls if "/companies/" in u], [new_link])
        self.assertEqual([(v.source_id, v.description) for v in got], [("new", "PHP")])

    def test_remotefirstjobs_page_without_article_is_a_failure_not_an_empty_posting(self):
        ctx, _ = make_ctx({**rfj_feeds(rss(rfj_item("first"))),
                           "https://remotefirstjobs.com/companies/x/jobs/first": "<html>redesigned</html>"})
        with self.assertRaises(HttpError) as err:
            self.assertEqual(list(remotefirstjobs.fetch(ctx)), [])
        self.assertIn("не открылись страницы вакансий: 1", str(err.exception))

    def test_remotefirstjobs_failed_page_skips_only_that_item_and_reports(self):
        feed = rss(rfj_item("first"), rfj_item("second"))
        ctx, _ = make_ctx({**rfj_feeds(feed),
                           "https://remotefirstjobs.com/companies/x/jobs/second": rfj_page("<p>PHP</p>")})
        got = []
        with self.assertRaises(HttpError) as err:
            for v in remotefirstjobs.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["second"])
        self.assertIn("не открылись страницы вакансий: 1", str(err.exception))


class DjinniTest(unittest.TestCase):
    def test_djinni_fields(self):
        v = djinni.parse(DJINNI_XML)[0]
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.tags, v.description, v.posted_at),
                         ("djinni", "https://djinni.co/jobs/862685-senior-php/", "https://djinni.co/jobs/862685-senior-php/",
                          "Senior PHP Developer (Yii2 / DevOps)", "PHP", "Yii2 & PHP 8", "2026-12-16"))

    def test_djinni_fetch(self):
        urls = [f"https://djinni.co/jobs/rss/?primary_keyword={k}" for k in ("PHP", "Fullstack", "Golang")]
        ctx, http = make_ctx({u: DJINNI_XML for u in urls})
        self.assertEqual(len(list(djinni.fetch(ctx))), 1)
        self.assertEqual(http.calls, urls)


class WpJobsTest(unittest.TestCase):
    def test_wpjobs_prefers_full_content(self):
        v = wpjobs.parse(WP_XML)[0]
        self.assertEqual(v.description, "Full text")
        self.assertEqual((v.source, v.source_id, v.title, v.posted_at),
                         ("wpjobs", "https://jobs.wordpress.net/?post_type=job&p=65056", "WordPress Developer",
                          "2026-12-18"))

    def test_wpjobs_falls_back_to_description(self):
        xml = WP_XML.replace("<content:encoded>&lt;p&gt;Full text&lt;/p&gt;</content:encoded>", "")
        self.assertEqual(wpjobs.parse(xml)[0].description, "We are looking for […]")


class RegistryRssTest(unittest.TestCase):
    def test_registered(self):
        for module in (remotefirstjobs, djinni, wpjobs):
            self.assertIs(SOURCES[module.NAME], module.fetch)
        self.assertIn("remotefirstjobs", REMOTE_ONLY)
        self.assertNotIn("djinni", REMOTE_ONLY)


if __name__ == "__main__":
    unittest.main()
