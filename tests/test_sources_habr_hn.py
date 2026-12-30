import json
import unittest

from jobhunt.http import HttpError
from jobhunt.sources import REMOTE_ONLY, SOURCES, habr, hnjobs
from jobhunt.sources._common import element_html, job_posting_ld
from tests.fakes import ALL_QUERIES
from tests.test_sources_json import make_ctx

HABR_ITEM = {
    "id": 1000168358,
    "href": "/vacancies/1000168358",
    "title": "Tech lead (PHP, Laravel)",
    "remoteWork": True,
    "publishedDate": {"date": "2026-12-13T10:27:58+03:00", "title": "13 декабря"},
    "company": {"id": 1, "title": "НОНТОН"},
    "employment": "full_time",
    "salary": {"from": None, "to": None, "currency": None, "formatted": "от 300 000 ₽"},
    "skills": [{"title": "PHP"}, {"title": "Laravel"}],
    "locations": [{"title": "Москва"}],
}


def habr_list(*items, total_pages=1):
    return {"list": list(items), "meta": {"totalResults": len(items), "perPage": 25, "currentPage": 1,
                                          "totalPages": total_pages}}


def habr_page(description: str) -> str:
    ld = json.dumps({"@context": "https://schema.org", "@type": "JobPosting", "description": description})
    return f'<html><script type="application/ld+json">{ld}</script></html>'


def habr_responses(*items, pages=None):
    responses = {habr.URL.format(q=q, n=1): habr_list() for q in ALL_QUERIES}
    responses[habr.URL.format(q="php", n=1)] = habr_list(*items)
    responses.update(pages or {})
    return responses


class JobPostingLdTest(unittest.TestCase):
    def test_job_posting_ld_finds_the_posting_among_blocks(self):
        html = ('<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>'
                '<script type="application/ld+json">{bad json</script>'
                '<script type="application/ld+json">{"@type": "JobPosting", "description": "<p>PHP</p>"}</script>')
        self.assertEqual(job_posting_ld(html)["description"], "<p>PHP</p>")
        self.assertEqual(job_posting_ld("<p>no ld</p>"), {})

    def test_job_posting_ld_inside_a_list_or_graph(self):
        listed = '<script type="application/ld+json">[{"@type": "Organization"}, {"@type": "JobPosting", "title": "A"}]</script>'
        graph = '<script type="application/ld+json">{"@graph": [{"@type": "JobPosting", "title": "B"}]}</script>'
        self.assertEqual(job_posting_ld(listed)["title"], "A")
        self.assertEqual(job_posting_ld(graph)["title"], "B")


class ElementHtmlTest(unittest.TestCase):
    def test_element_html_is_the_first_element_with_the_class_nested_tags_included(self):
        page = ('<div class="container position-description"><div class="description x">'
                '<p>A &amp; B</p><div><br/>C</div></div><div class="description">second</div></div>')
        self.assertEqual(element_html(page, "description"), "<p>A &amp; B</p><div><br/>C</div>")

    def test_element_html_without_the_class_is_empty(self):
        self.assertEqual(element_html("<div class='other'>x</div>", "description"), "")


class HabrTest(unittest.TestCase):
    PAGE = "https://career.habr.com/vacancies/1000168358"

    def test_habr_vacancy_takes_text_from_its_page(self):
        ctx, http = make_ctx(habr_responses(HABR_ITEM, pages={self.PAGE: habr_page("<p>PHP and SQL</p>")}))
        v = list(habr.fetch(ctx))[0]
        self.assertEqual(v.description, "PHP and SQL")
        self.assertEqual(v.location, "Москва · remote")
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.company, v.salary, v.employment, v.tags, v.posted_at),
                         ("habr", "1000168358", self.PAGE, "Tech lead (PHP, Laravel)", "НОНТОН", "от 300 000 ₽",
                          "full_time", "PHP, Laravel", "2026-12-13"))

    def test_habr_page_without_posting_skips_the_vacancy_and_reports(self):
        other = {**HABR_ITEM, "id": 2, "href": "/vacancies/2"}
        pages = {self.PAGE: "<html>no ld</html>", "https://career.habr.com/vacancies/2": habr_page("<p>PHP</p>")}
        ctx, _ = make_ctx(habr_responses(HABR_ITEM, other, pages=pages))
        got = []
        with self.assertRaises(HttpError) as err:
            for v in habr.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["2"])
        self.assertIn("posting pages did not open: 1", str(err.exception))

    def test_habr_failed_page_skips_the_vacancy_and_reports(self):
        ctx, _ = make_ctx(habr_responses(HABR_ITEM))  # the page has no canned answer: HttpError
        with self.assertRaises(HttpError):
            list(habr.fetch(ctx))

    def test_habr_known_or_old_vacancies_open_no_page(self):
        old = {**HABR_ITEM, "id": 3, "href": "/vacancies/3", "publishedDate": {"date": "2026-01-01T10:00:00+03:00"}}
        ctx, http = make_ctx(habr_responses(HABR_ITEM, old), is_known=lambda s, i: i == "1000168358")
        self.assertEqual(list(habr.fetch(ctx)), [])
        self.assertFalse([u for u in http.calls if "/vacancies/" in u and "api" not in u])

    def test_habr_pages_up_to_the_total_and_the_cap(self):
        responses = {habr.URL.format(q=q, n=n): habr_list(total_pages=99) for q in ALL_QUERIES for n in range(1, 99)}
        ctx, http = make_ctx(responses)
        list(habr.fetch(ctx))
        self.assertEqual(len([u for u in http.calls if "q=php&" in u]), habr.MAX_PAGES)


class HnJobsTest(unittest.TestCase):
    ITEM = {"by": "acme", "id": 50950255, "time": 1797595261, "type": "job",
            "title": "Acme (YC S21) Is Hiring a Senior PHP Engineer", "url": "https://acme.example/jobs/1",
            "text": "<p>Remote, Laravel</p>"}

    def test_hnjobs_company_from_title(self):
        self.assertEqual(hnjobs.company_from_title("Acme (YC S21) Is Hiring a Backend Engineer"), "Acme")
        self.assertEqual(hnjobs.company_from_title("Beta is hiring PHP devs"), "Beta")
        self.assertEqual(hnjobs.company_from_title("Senior PHP engineer wanted"), "")

    def test_hnjobs_fields(self):
        v = hnjobs.parse_item(self.ITEM)
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.company, v.description, v.posted_at),
                         ("hnjobs", "50950255", "https://acme.example/jobs/1", self.ITEM["title"], "Acme",
                          "Remote, Laravel", "2026-12-18"))

    def test_hnjobs_without_url_links_to_hn(self):
        v = hnjobs.parse_item({**self.ITEM, "url": None})
        self.assertEqual(v.url, "https://news.ycombinator.com/item?id=50950255")

    def test_hnjobs_requests_only_unknown_items(self):
        responses = {hnjobs.IDS_URL: [1, 2], hnjobs.ITEM_URL.format(id=2): {**self.ITEM, "id": 2}}
        ctx, http = make_ctx(responses, is_known=lambda s, i: i == "1")
        self.assertEqual([v.source_id for v in hnjobs.fetch(ctx)], ["2"])
        self.assertNotIn(hnjobs.ITEM_URL.format(id=1), http.calls)
        self.assertNotIn("https://acme.example/jobs/1", http.calls)

    def test_hnjobs_skips_dead_and_non_job_items(self):
        responses = {hnjobs.IDS_URL: [1, 2, 3],
                     hnjobs.ITEM_URL.format(id=1): {**self.ITEM, "id": 1, "dead": True},
                     hnjobs.ITEM_URL.format(id=2): {**self.ITEM, "id": 2, "type": "story"},
                     hnjobs.ITEM_URL.format(id=3): {**self.ITEM, "id": 3}}
        ctx, _ = make_ctx(responses)
        self.assertEqual([v.source_id for v in hnjobs.fetch(ctx)], ["3"])

    def test_hnjobs_failed_item_is_skipped_and_reported(self):
        responses = {hnjobs.IDS_URL: [1, 2], hnjobs.ITEM_URL.format(id=2): {**self.ITEM, "id": 2}}
        ctx, _ = make_ctx(responses)
        got = []
        with self.assertRaises(HttpError):
            for v in hnjobs.fetch(ctx):
                got.append(v.source_id)
        self.assertEqual(got, ["2"])


class RegistryHabrHnTest(unittest.TestCase):
    def test_registered(self):
        for module in (habr, hnjobs):
            self.assertIs(SOURCES[module.NAME], module.fetch)
            self.assertNotIn(module.NAME, REMOTE_ONLY)


if __name__ == "__main__":
    unittest.main()
