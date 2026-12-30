import unittest

from jobhunt.sources import REMOTE_ONLY, SOURCES, getonbrd, workable
from tests.fakes import ALL_PHRASES
from tests.test_sources_json import make_ctx

WORKABLE_JOB = {
    "id": "b2bcf130-445c-445c-9a79-49c791db6049",
    "title": "Senior Software Engineer - PHP",
    "state": "published",
    "description": "<p><strong>Creditstar Group</strong> is growing</p>",
    "employmentType": "Full-time",
    "benefitsSection": "<ul><li>Dynamic work</li></ul>",
    "requirementsSection": "<p>5-7+ years of commercial PHP</p>",
    "url": "https://jobs.workable.com/view/o58YHA3sdmzDnt2BvQEf9R/remote-senior-software-engineer",
    "language": "en",
    "locations": ["TELECOMMUTE", "Lithuania"],
    "location": {"city": "", "subregion": None, "countryName": "Lithuania"},
    "created": "2026-12-11T11:46:56.114Z",
    "department": "Engineering",
    "company": {"id": "2d45", "title": "Creditstar", "website": "https://www.creditstar.com/"},
    "workplace": "remote",
}

GOB_JOB = {
    "id": "technical-support-engineer-laravel-php-fansapi-remote",
    "type": "job",
    "attributes": {
        "title": "Technical Support Engineer (Laravel/PHP)",
        "description": "<p>Laravel/PHP support</p>",
        "functions": "<p>Debug APIs</p>",
        "desirable": "<p>Stripe</p>",
        "benefits": "<p>Remote</p>",
        "projects": "<p>FansAPI builds APIs</p>",
        "remote": True,
        "remote_modality": "fully_remote",
        "countries": ["Remote"],
        "min_salary": 2700,
        "max_salary": 4000,
        "published_at": 1797283279,
        "company": {"data": {"id": "fansapi", "type": "company", "attributes": {"name": "FansAPI"}}},
    },
    "links": {"public_url": "https://www.getonbrd.com/jobs/technical-support-engineer-laravel-php-fansapi-remote"},
}


class WorkableTest(unittest.TestCase):
    def test_workable_fields(self):
        v = workable.parse({"jobs": [WORKABLE_JOB]})[0]
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.company, v.employment, v.tags),
                         ("workable", WORKABLE_JOB["id"], WORKABLE_JOB["url"], "Senior Software Engineer - PHP",
                          "Creditstar", "Full-time", "Engineering"))
        for part in ("Creditstar Group is growing", "5-7+ years of commercial PHP", "Dynamic work"):
            self.assertIn(part, v.description)
        self.assertNotIn("<", v.description)

    def test_workable_location_drops_telecommute(self):
        v = workable.parse({"jobs": [WORKABLE_JOB]})[0]
        self.assertEqual(v.location, "Lithuania")
        self.assertEqual(v.posted_at, "2026-12-11")

    def test_workable_stops_after_max_pages_even_if_tokens_keep_coming(self):
        responses = {}
        for q in ALL_PHRASES:
            base = workable.URL.format(q=q)
            responses[base] = {"jobs": [], "nextPageToken": "t1"}
            for n in range(1, 10):
                responses[f"{base}&pageToken=t{n}"] = {"jobs": [], "nextPageToken": f"t{n + 1}"}
        ctx, http = make_ctx(responses)
        list(workable.fetch(ctx))
        per_query = [u for u in http.calls if "query=php&" in u]
        self.assertEqual(len(per_query), workable.MAX_PAGES)

    def test_workable_token_is_quoted(self):
        base = workable.URL.format(q="php")
        responses = {workable.URL.format(q=q): {"jobs": []} for q in ALL_PHRASES}
        responses[base] = {"jobs": [], "nextPageToken": "a+b/c="}
        responses[f"{base}&pageToken=a%2Bb%2Fc%3D"] = {"jobs": []}
        ctx, http = make_ctx(responses)
        list(workable.fetch(ctx))
        self.assertIn(f"{base}&pageToken=a%2Bb%2Fc%3D", http.calls)

    def test_workable_old_postings_are_dropped(self):
        old = {**WORKABLE_JOB, "id": "old", "created": "2023-09-28T10:00:00Z"}
        responses = {workable.URL.format(q=q): {"jobs": []} for q in ALL_PHRASES}
        responses[workable.URL.format(q="php")] = {"jobs": [old, WORKABLE_JOB]}
        ctx, _ = make_ctx(responses)
        self.assertEqual([v.source_id for v in workable.fetch(ctx)], [WORKABLE_JOB["id"]])


class GetOnBoardTest(unittest.TestCase):
    def test_getonbrd_company_comes_from_the_expanded_company(self):
        v = getonbrd.parse({"data": [GOB_JOB]})[0]
        self.assertEqual(v.company, "FansAPI")
        self.assertEqual(v.salary, "2700-4000 USD month")

    def test_getonbrd_fields(self):
        v = getonbrd.parse({"data": [GOB_JOB]})[0]
        self.assertEqual((v.source, v.source_id, v.url, v.title, v.location, v.posted_at),
                         ("getonbrd", GOB_JOB["id"], GOB_JOB["links"]["public_url"],
                          "Technical Support Engineer (Laravel/PHP)", "Remote; fully_remote", "2026-12-14"))
        for part in ("Laravel/PHP support", "Debug APIs", "Stripe", "FansAPI builds APIs"):
            self.assertIn(part, v.description)

    def test_getonbrd_company_without_expansion_is_empty(self):
        job = {**GOB_JOB, "attributes": {**GOB_JOB["attributes"], "company": {"data": {"id": 1, "type": "company"}}}}
        self.assertEqual(getonbrd.parse({"data": [job]})[0].company, "")


class ShapeAndRegistryTest(unittest.TestCase):
    def test_wrong_shape_raises(self):
        for parse in (workable.parse, getonbrd.parse):
            with self.assertRaises(ValueError):
                parse({"unexpected": 1})

    def test_registered_and_remote_only(self):
        for module in (workable, getonbrd):
            self.assertIs(SOURCES[module.NAME], module.fetch)
        self.assertIn("workable", REMOTE_ONLY)
        self.assertNotIn("remotar", SOURCES)
        self.assertNotIn("getonbrd", REMOTE_ONLY)


if __name__ == "__main__":
    unittest.main()
