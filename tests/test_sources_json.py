import unittest

from jobhunt.http import HttpError
from jobhunt.sources import SOURCES, FetchContext
from jobhunt.sources import himalayas, jobicy, remoteok, remotive, workingnomads
from tests.fakes import FakeHttp

HIMA_JOB = {
    "guid": "https://himalayas.app/companies/acme/jobs/senior-php",
    "title": "Senior PHP Developer",
    "companyName": "Acme",
    "locationRestrictions": [],
    "minSalary": 60000,
    "maxSalary": 90000,
    "currency": "USD",
    "salaryPeriod": "annual",
    "employmentType": "Full Time",
    "seniority": ["Senior"],
    "pubDate": 1797104552,
    "description": "<p>PHP &amp; Laravel</p>",
    "applicationLink": "https://himalayas.app/apply/1",
}

JOBICY_JOB = {
    "id": 161754,
    "url": "https://jobicy.com/jobs/161754-senior-php",
    "jobTitle": "Senior PHP Developer",
    "companyName": "Fever",
    "jobGeo": "Spain",
    "jobType": ["Full-Time", "Contract"],
    "jobLevel": "Senior",
    "salaryMin": 35,
    "salaryMax": 50,
    "salaryCurrency": "EUR",
    "salaryPeriod": "yearly",
    "jobDescription": "<p>Build <b>things</b></p>",
    "pubDate": "2026-12-14T03:20:46+00:00",
}

NOMADS_JOB = {
    "url": "https://www.workingnomads.com/job/go/2097825/",
    "title": "Senior Magento Developer",
    "company_name": "lemon.io",
    "location": "Europe",
    "tags": "magento,php",
    "description": "<p>Magento &amp; PHP</p>",
    "pub_date": "2026-12-14T14:00:37-05:00",
}

REMOTEOK_JOB = {
    "id": "1138848",
    "url": "https://remoteok.com/remote-jobs/1138848",
    "position": "PHP Engineer",
    "company": "D2B",
    "location": "Worldwide",
    "tags": ["php", "laravel"],
    "salary_min": 80000,
    "salary_max": 120000,
    "description": "<p>Remote &amp; fun</p>",
    "date": "2026-12-10T08:01:04+00:00",
    "apply_url": "https://remoteok.com/apply/1138848",
}

REMOTIVE_JOB = {
    "id": 1680495,
    "url": "https://remotive.com/remote-jobs/software-dev/php-1680495",
    "title": "PHP Developer",
    "company_name": "Coalition",
    "candidate_required_location": "Worldwide",
    "salary": "$35k-$52k",
    "job_type": "full_time",
    "tags": ["php", "mysql"],
    "description": "<div>Hello &amp; welcome</div>",
    "publication_date": "2026-12-11T20:18:13",
}


def hima_url(q, n):
    return f"https://himalayas.app/jobs/api/search?q={q}&sort=recent&page={n}"


def hima_job(n, ts=1797104552):
    return {**HIMA_JOB, "guid": f"https://himalayas.app/jobs/{n}", "pubDate": ts}


def make_ctx(responses, cutoff="2026-11-15", is_known=None):
    http = FakeHttp(responses)
    return FetchContext(http=http, cutoff=cutoff, is_known=is_known or (lambda source, source_id: False)), http


class HimalayasTest(unittest.TestCase):
    def test_himalayas_parse_maps_fields(self):
        v = himalayas.parse({"jobs": [HIMA_JOB]})[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.location, v.salary, v.employment, v.tags,
             v.description, v.posted_at, v.apply_url),
            ("himalayas", HIMA_JOB["guid"], HIMA_JOB["guid"], "Senior PHP Developer", "Acme", "Worldwide",
             "60000-90000 USD annual", "Full Time", "Senior", "PHP & Laravel", "2026-12-12",
             "https://himalayas.app/apply/1"),
        )

    def test_himalayas_location_lists_countries_and_empty_salary(self):
        job = {**HIMA_JOB, "locationRestrictions": ["Georgia", "Poland"], "minSalary": None, "maxSalary": None}
        v = himalayas.parse({"jobs": [job]})[0]
        self.assertEqual(v.location, "Georgia, Poland")
        self.assertEqual(v.salary, "")

    def test_himalayas_missing_values_do_not_become_none_strings(self):
        job = {"guid": "g1", "title": "T", "minSalary": 50000, "maxSalary": None, "currency": None,
               "salaryPeriod": "annual", "employmentType": None, "seniority": None, "applicationLink": None,
               "description": None, "pubDate": None, "companyName": None}
        v = himalayas.parse({"jobs": [job]})[0]
        self.assertEqual(v.salary, "50000 annual")
        for value in (v.company, v.employment, v.tags, v.description, v.posted_at, v.apply_url):
            self.assertEqual(value, "")
        self.assertNotIn("None", repr(v))

    def test_himalayas_stops_when_page_is_older_than_cutoff(self):
        old = 1700000000  # 2023
        responses = {}
        for q in himalayas.QUERIES:
            responses[hima_url(q, 1)] = {"jobs": [hima_job(f"{q}1a"), hima_job(f"{q}1b")]}
            # first item is a fresh pinned one, the rest are older than the cutoff
            responses[hima_url(q, 2)] = {"jobs": [hima_job(f"{q}2a"), hima_job(f"{q}2b", old), hima_job(f"{q}2c", old)]}
        ctx, http = make_ctx(responses)
        got = list(himalayas.fetch(ctx))
        self.assertTrue(all(hima_url(q, 3) not in http.calls for q in himalayas.QUERIES))
        self.assertIn(hima_url("php", 2), http.calls)
        self.assertEqual(len(got), len({v.source_id for v in got}))

    def test_himalayas_pinned_old_first_item_does_not_stop_paging(self):
        old = 1700000000
        responses = {q: {"jobs": []} for q in himalayas.QUERIES[1:]}
        responses = {hima_url(q, 1): payload for q, payload in responses.items()}
        responses[hima_url("php", 1)] = {"jobs": [hima_job("pinned", old), hima_job("a"), hima_job("b")]}
        responses[hima_url("php", 2)] = {"jobs": []}
        ctx, http = make_ctx(responses)
        list(himalayas.fetch(ctx))
        self.assertIn(hima_url("php", 2), http.calls)

    def test_himalayas_stops_on_empty_page(self):
        responses = {hima_url(q, 1): {"jobs": [hima_job(f"{q}1a"), hima_job(f"{q}1b")]}
                     for q in himalayas.QUERIES}
        responses.update({hima_url(q, 2): {"jobs": []} for q in himalayas.QUERIES})
        ctx, http = make_ctx(responses)
        list(himalayas.fetch(ctx))
        self.assertEqual(len(http.calls), 2 * len(himalayas.QUERIES))

    def test_himalayas_stops_after_two_fully_known_pages(self):
        responses = {hima_url(q, n): {"jobs": [hima_job(f"{q}{n}a"), hima_job(f"{q}{n}b")]}
                     for q in himalayas.QUERIES for n in (1, 2, 3)}
        ctx, http = make_ctx(responses, is_known=lambda source, source_id: True)
        list(himalayas.fetch(ctx))
        expected = [hima_url(q, n) for q in himalayas.QUERIES for n in (1, 2)]
        self.assertEqual(http.calls, expected)

    def test_himalayas_reads_on_while_pages_are_fresh_and_unknown(self):
        responses = {}
        for q in himalayas.QUERIES:
            for n in (1, 2, 3):
                responses[hima_url(q, n)] = {"jobs": [hima_job(f"{q}{n}a"), hima_job(f"{q}{n}b"), hima_job(f"{q}{n}c")]}
            responses[hima_url(q, 4)] = {"jobs": []}
        ctx, http = make_ctx(responses)
        got = list(himalayas.fetch(ctx))
        self.assertEqual(http.calls, [hima_url(q, n) for q in himalayas.QUERIES for n in (1, 2, 3, 4)])
        self.assertEqual(len(got), 9 * len(himalayas.QUERIES))

    def test_himalayas_known_count_is_reset_by_a_page_that_is_not_fully_known(self):
        known = {"https://himalayas.app/jobs/p1b", "https://himalayas.app/jobs/p3b"}
        responses = {hima_url("php", n): {"jobs": [hima_job(f"p{n}a"), hima_job(f"p{n}b")]} for n in (1, 2, 3, 4)}
        responses[hima_url("php", 5)] = {"jobs": []}
        responses.update({hima_url(q, 1): {"jobs": []} for q in himalayas.QUERIES[1:]})
        ctx, http = make_ctx(responses, is_known=lambda source, source_id: source_id in known)
        list(himalayas.fetch(ctx))
        # page 1 known, page 2 not (resets), page 3 known, page 4 not: never two in a row
        self.assertIn(hima_url("php", 5), http.calls)

    def test_himalayas_known_is_decided_before_the_page_is_yielded(self):
        stored = set()
        responses = {hima_url(q, n): {"jobs": [hima_job(f"{q}{n}a"), hima_job(f"{q}{n}b")]}
                     for q in himalayas.QUERIES for n in (1, 2, 3)}
        responses.update({hima_url(q, 4): {"jobs": []} for q in himalayas.QUERIES})
        ctx, http = make_ctx(responses, is_known=lambda source, source_id: source_id in stored)
        for v in himalayas.fetch(ctx):  # stored as soon as yielded, like the pipeline does
            stored.add(v.source_id)
        self.assertIn(hima_url("php", 3), http.calls)

    def test_himalayas_stops_at_page_30(self):
        responses = {hima_url(q, n): {"jobs": [hima_job(f"{q}{n}a"), hima_job(f"{q}{n}b")]}
                     for q in himalayas.QUERIES for n in range(1, 40)}
        ctx, http = make_ctx(responses)
        list(himalayas.fetch(ctx))
        self.assertIn(hima_url("php", 30), http.calls)
        self.assertNotIn(hima_url("php", 31), http.calls)

    def test_himalayas_unexpected_payload_is_an_error(self):
        for payload in ([], "oops", {"nojobs": 1}, {"jobs": "x"}, None):
            ctx, _ = make_ctx({hima_url(q, 1): payload for q in himalayas.QUERIES})
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "unexpected response shape"):
                list(himalayas.fetch(ctx))

    def test_himalayas_right_shape_without_jobs_is_empty(self):
        ctx, _ = make_ctx({hima_url(q, 1): {"jobs": []} for q in himalayas.QUERIES})
        self.assertEqual(list(himalayas.fetch(ctx)), [])

    def test_himalayas_yields_each_source_id_once_across_queries(self):
        same = {"jobs": [hima_job("x"), hima_job("y")]}
        responses = {hima_url(q, 1): same for q in himalayas.QUERIES}
        responses.update({hima_url(q, 2): {"jobs": []} for q in himalayas.QUERIES})
        ctx, _ = make_ctx(responses)
        ids = [v.source_id for v in himalayas.fetch(ctx)]
        self.assertEqual(sorted(ids), sorted(set(ids)))
        self.assertEqual(len(ids), 2)

    def test_himalayas_fetch_yields_before_http_error(self):
        ctx, _ = make_ctx({hima_url("php", 1): {"jobs": [hima_job("a"), hima_job("b")]}})
        it = himalayas.fetch(ctx)
        self.assertEqual(next(it).source_id, "https://himalayas.app/jobs/a")
        self.assertEqual(next(it).source_id, "https://himalayas.app/jobs/b")
        with self.assertRaises(HttpError):
            next(it)  # page 2 is not canned


class JobicyTest(unittest.TestCase):
    def test_jobicy_parse(self):
        v = jobicy.parse({"jobs": [JOBICY_JOB]})[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.location, v.employment, v.tags, v.salary,
             v.description, v.posted_at),
            ("jobicy", "161754", JOBICY_JOB["url"], "Senior PHP Developer", "Fever", "Spain",
             "Full-Time, Contract", "Senior", "35-50 EUR yearly", "Build things", "2026-12-14"),
        )

    def test_jobicy_no_salary_and_missing_values(self):
        job = {"id": 1, "url": "u", "jobTitle": "T", "jobType": None, "jobLevel": None, "salaryMin": None,
               "salaryMax": None, "jobDescription": None, "jobGeo": None}
        v = jobicy.parse({"jobs": [job]})[0]
        self.assertEqual((v.salary, v.employment, v.tags, v.description, v.location, v.company), ("",) * 6)

    def test_jobicy_salary_without_currency_has_no_double_space(self):
        job = {**JOBICY_JOB, "salaryCurrency": None}
        self.assertEqual(jobicy.parse({"jobs": [job]})[0].salary, "35-50 yearly")

    def test_jobicy_unexpected_payload_is_an_error(self):
        urls = [f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={t}" for t in jobicy.TAGS]
        ctx, _ = make_ctx({u: ["bad"] for u in urls})
        with self.assertRaisesRegex(ValueError, "unexpected response shape"):
            list(jobicy.fetch(ctx))

    def test_short_fields_are_unescaped_but_identifiers_are_not(self):
        job = {**JOBICY_JOB, "id": "a&amp;b", "url": "https://jobicy.com/j?a=1&amp;b=2",
               "companyName": "A &#038; B", "jobTitle": "C &amp; D", "jobGeo": "E &amp; F"}
        v = jobicy.parse({"jobs": [job]})[0]
        self.assertEqual((v.company, v.title, v.location), ("A & B", "C & D", "E & F"))
        self.assertEqual((v.source_id, v.url), ("a&amp;b", "https://jobicy.com/j?a=1&amp;b=2"))

    def test_short_fields_are_unescaped_in_every_json_source(self):
        esc = {"title": "T &amp; U", "company": "A &#038; B", "location": "L &amp; M"}
        got = [
            himalayas.parse({"jobs": [{**HIMA_JOB, "title": esc["title"], "companyName": esc["company"],
                                       "locationRestrictions": [esc["location"]]}]})[0],
            workingnomads.parse([{**NOMADS_JOB, "title": esc["title"], "company_name": esc["company"],
                                  "location": esc["location"]}])[0],
            remoteok.parse([{**REMOTEOK_JOB, "position": esc["title"], "company": esc["company"],
                             "location": esc["location"]}])[0],
            remotive.parse({"jobs": [{**REMOTIVE_JOB, "title": esc["title"], "company_name": esc["company"],
                                      "candidate_required_location": esc["location"]}]})[0],
        ]
        for v in got:
            with self.subTest(source=v.source):
                self.assertEqual((v.title, v.company, v.location), ("T & U", "A & B", "L & M"))

    def test_jobicy_fetch_dedupes_across_tags_and_skips_items_that_are_not_objects(self):
        urls = {t: f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={t}" for t in jobicy.TAGS}
        ctx, http = make_ctx({**{u: {"jobs": ["bad"]} for u in urls.values()}, urls["php"]: {"jobs": [JOBICY_JOB]},
                              urls["laravel"]: {"jobs": [JOBICY_JOB]}})
        got = list(jobicy.fetch(ctx))
        self.assertEqual([v.source_id for v in got], ["161754"])
        self.assertEqual(http.calls, list(urls.values()))


class WorkingNomadsTest(unittest.TestCase):
    def test_workingnomads_parse(self):
        v = workingnomads.parse([NOMADS_JOB])[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.location, v.tags, v.description, v.posted_at),
            ("workingnomads", NOMADS_JOB["url"], NOMADS_JOB["url"], "Senior Magento Developer", "lemon.io",
             "Europe", "magento,php", "Magento & PHP", "2026-12-14"),
        )

    def test_workingnomads_fetch_and_unexpected_payload(self):
        url = "https://www.workingnomads.com/api/exposed_jobs/"
        ctx, _ = make_ctx({url: [NOMADS_JOB, {**NOMADS_JOB, "tags": None, "location": None}]})
        got = list(workingnomads.fetch(ctx))
        self.assertEqual(len(got), 1)  # same url twice: yielded once
        ctx, _ = make_ctx({url: []})
        self.assertEqual(list(workingnomads.fetch(ctx)), [])
        ctx, _ = make_ctx({url: {"jobs": []}})
        with self.assertRaisesRegex(ValueError, "unexpected response shape"):
            list(workingnomads.fetch(ctx))

    def test_workingnomads_missing_values(self):
        v = workingnomads.parse([{"url": "u", "title": "T", "tags": None, "location": None}])[0]
        self.assertEqual((v.tags, v.location, v.company, v.description, v.posted_at), ("",) * 5)


class RemoteOkTest(unittest.TestCase):
    def test_remoteok_parse_maps_fields(self):
        v = remoteok.parse([REMOTEOK_JOB])[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.location, v.tags, v.salary, v.description,
             v.posted_at, v.apply_url),
            ("remoteok", "1138848", REMOTEOK_JOB["url"], "PHP Engineer", "D2B", "Worldwide", "php, laravel",
             "80000-120000 USD yearly", "Remote & fun", "2026-12-10", "https://remoteok.com/apply/1138848"),
        )

    def test_remoteok_no_salary_when_max_is_zero_or_missing(self):
        for extra in ({"salary_min": 0, "salary_max": 0}, {"salary_min": None, "salary_max": None}):
            self.assertEqual(remoteok.parse([{**REMOTEOK_JOB, **extra}])[0].salary, "")

    def test_remoteok_skips_legal_notice_element(self):
        got = remoteok.parse([{"legal": "terms"}, REMOTEOK_JOB])
        self.assertEqual([v.source_id for v in got], ["1138848"])

    def test_remoteok_fetch_dedupes_across_tags(self):
        urls = [f"https://remoteok.com/api?tag={t}" for t in remoteok.TAGS]
        ctx, http = make_ctx({u: [{"legal": "x"}, REMOTEOK_JOB] for u in urls})
        self.assertEqual([v.source_id for v in remoteok.fetch(ctx)], ["1138848"])
        self.assertEqual(http.calls, urls)

    def test_remoteok_missing_values_and_bad_payload(self):
        v = remoteok.parse([{"id": 5, "url": "u", "position": "P", "tags": None, "company": None,
                             "description": None, "date": None, "apply_url": None}])[0]
        self.assertEqual((v.tags, v.company, v.description, v.posted_at, v.apply_url), ("",) * 5)
        urls = [f"https://remoteok.com/api?tag={t}" for t in remoteok.TAGS]
        ctx, _ = make_ctx({u: [] for u in urls})
        self.assertEqual(list(remoteok.fetch(ctx)), [])
        ctx, _ = make_ctx({u: {"jobs": []} for u in urls})
        with self.assertRaisesRegex(ValueError, "unexpected response shape"):
            list(remoteok.fetch(ctx))


class RemotiveTest(unittest.TestCase):
    def test_remotive_parse(self):
        v = remotive.parse({"jobs": [REMOTIVE_JOB]})[0]
        self.assertEqual(
            (v.source, v.source_id, v.url, v.title, v.company, v.location, v.salary, v.employment, v.tags,
             v.description, v.posted_at),
            ("remotive", "1680495", REMOTIVE_JOB["url"], "PHP Developer", "Coalition", "Worldwide", "$35k-$52k",
             "full_time", "php, mysql", "Hello & welcome", "2026-12-11"),
        )

    def test_remotive_fetch_and_unexpected_payload(self):
        url = "https://remotive.com/api/remote-jobs?category=software-dev"
        ctx, _ = make_ctx({url: {"jobs": [REMOTIVE_JOB, REMOTIVE_JOB]}})
        self.assertEqual(len(list(remotive.fetch(ctx))), 1)
        ctx, _ = make_ctx({url: {"jobs": []}})
        self.assertEqual(list(remotive.fetch(ctx)), [])
        ctx, _ = make_ctx({url: [1, 2]})
        with self.assertRaisesRegex(ValueError, "unexpected response shape"):
            list(remotive.fetch(ctx))

    def test_remotive_missing_values(self):
        v = remotive.parse({"jobs": [{"id": 1, "url": "u", "title": "T", "salary": None, "tags": None}]})[0]
        self.assertEqual((v.salary, v.tags, v.company, v.location, v.employment), ("",) * 5)


class RegistryTest(unittest.TestCase):
    def test_registry_has_json_sources(self):
        self.assertLessEqual({"himalayas", "jobicy", "workingnomads", "remoteok", "remotive"}, set(SOURCES))

    def test_names_match_registry_keys(self):
        for module in (himalayas, jobicy, workingnomads, remoteok, remotive):
            self.assertIs(SOURCES[module.NAME], module.fetch)


class FakeHttpTest(unittest.TestCase):
    def test_unknown_url_raises_and_calls_recorded(self):
        http = FakeHttp({"a": {"x": 1}})
        self.assertEqual(http.get_json("a"), {"x": 1})
        with self.assertRaises(HttpError):
            http.get_text("b")
        self.assertEqual(http.calls, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
