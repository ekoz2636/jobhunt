import unittest

from jobhunt.sources import REMOTE_ONLY, SOURCES, arbeitnow, getmatch, jobgether, landingjobs, lever
from tests.test_sources_json import make_ctx

LEVER_JOB = {
    "id": "15dea937-cbe2-4f61-a953-a444da9c243c",
    "text": "Senior PHP Developer",
    "hostedUrl": "https://jobs.lever.co/jobgether/15dea937",
    "applyUrl": "https://jobs.lever.co/jobgether/15dea937/apply",
    "categories": {"commitment": "Full-time", "department": "Security & IT", "location": "Canada", "team": "IT",
                   "allLocations": ["Canada", "Brazil"]},
    "createdAt": 1796957935688,
    "descriptionPlain": "This position is listed on behalf of a partner company.",
    "lists": [{"text": "Accountabilities", "content": "<li><p>Lead the triage of PHP incidents</p></li>"}],
    "additionalPlain": "How Jobgether works: matching.",
    "workplaceType": "remote",
}

ARBEITNOW_JOB = {
    "slug": "senior-php-developer-berlin-216172",
    "company_name": "QESTIT",
    "title": "Senior PHP Developer (m/w/d)",
    "description": "<p>Symfony &amp; PHP</p>",
    "remote": True,
    "url": "https://www.arbeitnow.com/jobs/companies/qestit/senior-php-developer-berlin-216172",
    "tags": ["Remote", "Backend"],
    "job_types": ["Vollzeit"],
    "location": "Berlin",
    "created_at": 1797595261,
}

LANDING_JOB = {
    "id": 19066,
    "title": "Senior PHP Developer",
    "url": "https://landing.jobs/at/inscale/senior-php-developer-in-lisbon-2026",
    "published_at": "2026-12-16T09:38:38.127Z",
    "remote": True,
    "locations": [{"city": "Lisbon", "country_code": "PT"}],
    "type": "Full-time",
    "gross_salary_low": 50000,
    "gross_salary_high": 60000,
    "currency_code": "EUR",
    "role_description": "<p>Our client builds retail</p>",
    "main_requirements": "<ul><li>PHP 8</li></ul>",
    "nice_to_have": "<ul><li>Kafka</li></ul>",
    "perks": "<ul><li>14 salaries</li></ul>",
}

GETMATCH_OFFER = {
    "id": 37629,
    "position": "Senior PHP Developer",
    "published_at": "2026-12-18T12:32:15.085307",
    "url": "/vacancies/37629-data-engineer",
    "company": {"id": None, "name": "Компания скрыта (Банк)"},
    "location_items": [{"label": "Москва", "format": "office", "exclude": False},
                       {"label": "Россия", "format": "remote", "exclude": False}],
    "salary_description": "от 300 000 ₽/мес на руки",
    "description_html": "<p>Пишем на PHP и Laravel</p>",
    "offer_description": "<b>Что делать:</b> другое",
}


class LeverTest(unittest.TestCase):
    def test_lever_text_joins_plain_description_lists_and_additional(self):
        v = lever.parse([LEVER_JOB], "jobgether", "Jobgether")[0]
        self.assertEqual((v.source, v.company, v.posted_at), ("jobgether", "Jobgether", "2026-12-11"))
        for part in ("listed on behalf", "Accountabilities", "Lead the triage", "How Jobgether works"):
            self.assertIn(part, v.description)
        self.assertNotIn("<", v.description)

    def test_lever_fields(self):
        v = lever.parse([LEVER_JOB], "lever", "Acme")[0]
        self.assertEqual((v.source_id, v.url, v.apply_url, v.title, v.location, v.employment, v.tags),
                         (LEVER_JOB["id"], LEVER_JOB["hostedUrl"], LEVER_JOB["applyUrl"], "Senior PHP Developer",
                          "Canada, Brazil · remote", "Full-time", "IT"))

    def test_lever_location_falls_back_to_the_single_location(self):
        job = {**LEVER_JOB, "categories": {"location": "Canada"}, "workplaceType": ""}
        self.assertEqual(lever.parse([job], "lever", "Acme")[0].location, "Canada")

    def test_lever_wrong_shape_raises(self):
        with self.assertRaises(ValueError):
            lever.parse({"ok": False}, "lever", "Acme")


class JobgetherTest(unittest.TestCase):
    def test_jobgether_reads_the_it_team_feed(self):
        ctx, http = make_ctx({jobgether.URL: [LEVER_JOB]})
        got = list(jobgether.fetch(ctx))
        # Jobgether hides the employer: its own name as the company would merge different employers' postings
        # in the company-and-title dedupe and send the hiring-sites probe to its own unfiltered board.
        self.assertEqual([(v.source, v.company) for v in got], [("jobgether", "")])
        self.assertEqual(http.calls, ["https://api.lever.co/v0/postings/jobgether?mode=json&team=IT"])


class ArbeitnowTest(unittest.TestCase):
    def page(self, n, jobs, next_url="x"):
        return arbeitnow.URL.format(n=n), {"data": jobs, "links": {"next": next_url}}

    def test_arbeitnow_fields(self):
        v = arbeitnow.parse({"data": [ARBEITNOW_JOB]})[0]
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.company, v.location, v.employment, v.tags,
                          v.description, v.posted_at),
                         ("arbeitnow", ARBEITNOW_JOB["slug"], ARBEITNOW_JOB["url"], "Senior PHP Developer (m/w/d)",
                          "QESTIT", "Berlin · remote", "Vollzeit", "Remote, Backend", "Symfony & PHP", "2026-12-18"))

    def test_arbeitnow_stops_at_max_pages_when_next_never_ends(self):
        responses = dict(self.page(n, [{**ARBEITNOW_JOB, "slug": f"s{n}"}]) for n in range(1, 30))
        ctx, http = make_ctx(responses)
        list(arbeitnow.fetch(ctx))
        self.assertEqual(len(http.calls), arbeitnow.MAX_PAGES)

    def test_arbeitnow_stops_on_a_page_without_fresh_postings(self):
        old = {**ARBEITNOW_JOB, "slug": "old", "created_at": 1700000000}
        responses = dict([self.page(1, [ARBEITNOW_JOB]), self.page(2, [old]), self.page(3, [ARBEITNOW_JOB])])
        ctx, http = make_ctx(responses)
        self.assertEqual([v.source_id for v in arbeitnow.fetch(ctx)], [ARBEITNOW_JOB["slug"]])
        self.assertEqual(len(http.calls), 2)

    def test_arbeitnow_stops_when_there_is_no_next_page(self):
        ctx, http = make_ctx(dict([self.page(1, [ARBEITNOW_JOB], next_url=None)]))
        list(arbeitnow.fetch(ctx))
        self.assertEqual(len(http.calls), 1)


class LandingJobsTest(unittest.TestCase):
    def test_landingjobs_company_is_taken_from_the_url(self):
        self.assertEqual(landingjobs.parse([LANDING_JOB])[0].company, "inscale")

    def test_landingjobs_fields(self):
        v = landingjobs.parse([LANDING_JOB])[0]
        self.assertEqual((v.source, v.source_id, v.location, v.salary, v.employment, v.posted_at),
                         ("landingjobs", "19066", "Lisbon PT · remote", "50000-60000 EUR year", "Full-time",
                          "2026-12-16"))
        for part in ("Our client builds retail", "PHP 8", "Kafka", "14 salaries"):
            self.assertIn(part, v.description)

    def test_landingjobs_pages_until_empty_without_stopping_on_dates(self):
        old = {**LANDING_JOB, "id": 1, "published_at": "2025-02-26T09:38:38Z"}
        responses = {landingjobs.URL.format(n=0): [old], landingjobs.URL.format(n=50): [LANDING_JOB],
                     landingjobs.URL.format(n=100): []}
        ctx, http = make_ctx(responses)
        self.assertEqual([v.source_id for v in landingjobs.fetch(ctx)], ["19066"])
        self.assertEqual(len(http.calls), 3)

    def test_landingjobs_stops_at_max_pages(self):
        responses = {landingjobs.URL.format(n=50 * i): [{**LANDING_JOB, "id": i}] for i in range(40)}
        ctx, http = make_ctx(responses)
        list(landingjobs.fetch(ctx))
        self.assertEqual(len(http.calls), landingjobs.MAX_PAGES)


class GetMatchTest(unittest.TestCase):
    def test_getmatch_url_is_absolute(self):
        self.assertEqual(getmatch.parse({"offers": [GETMATCH_OFFER]})[0].url,
                         "https://getmatch.ru/vacancies/37629-data-engineer")

    def test_getmatch_fields(self):
        v = getmatch.parse({"offers": [GETMATCH_OFFER]})[0]
        self.assertEqual((v.source, v.source_id, v.title, v.company, v.location, v.salary, v.description,
                          v.posted_at),
                         ("getmatch", "37629", "Senior PHP Developer", "Компания скрыта (Банк)",
                          "Москва (office); Россия (remote)", "от 300 000 ₽/мес на руки", "Пишем на PHP и Laravel",
                          "2026-12-18"))

    def test_getmatch_falls_back_to_the_offer_description(self):
        offer = {**GETMATCH_OFFER, "description_html": ""}
        self.assertEqual(getmatch.parse({"offers": [offer]})[0].description, "Что делать: другое")

    def test_getmatch_pages_until_the_total(self):
        responses = {getmatch.URL.format(n=0): {"meta": {"total": 150}, "offers": [GETMATCH_OFFER]},
                     getmatch.URL.format(n=100): {"meta": {"total": 150}, "offers": [{**GETMATCH_OFFER, "id": 2}]}}
        ctx, http = make_ctx(responses)
        self.assertEqual([v.source_id for v in getmatch.fetch(ctx)], ["37629", "2"])
        self.assertEqual(len(http.calls), 2)

    def test_getmatch_stops_at_max_pages(self):
        responses = {getmatch.URL.format(n=100 * i): {"meta": {"total": 10 ** 6}, "offers": []} for i in range(30)}
        ctx, http = make_ctx(responses)
        list(getmatch.fetch(ctx))
        self.assertEqual(len(http.calls), getmatch.MAX_PAGES)


class RegistryBulkTest(unittest.TestCase):
    def test_registered(self):
        for module in (jobgether, arbeitnow, landingjobs, getmatch):
            self.assertIs(SOURCES[module.NAME], module.fetch)
        self.assertIn("jobgether", REMOTE_ONLY)
        self.assertNotIn("lever", SOURCES)


if __name__ == "__main__":
    unittest.main()
