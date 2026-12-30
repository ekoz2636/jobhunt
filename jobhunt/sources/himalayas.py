from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, is_fresh, job_list, join, label, salary, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "himalayas"
QUERIES = ("php", "laravel", "symfony", "full%20stack%20typescript", "golang")
URL = "https://himalayas.app/jobs/api/search?q={q}&sort=recent&page={n}"
MAX_PAGE = 30


def parse(payload: object) -> list[Vacancy]:
    result = []
    for job in job_list(payload):
        countries = job.get("locationRestrictions")
        result.append(Vacancy(
            source=NAME,
            source_id=text(job.get("guid")),
            url=text(job.get("guid")),
            title=label(job.get("title")),
            company=label(job.get("companyName")),
            location=label(join(countries)) if countries else "Worldwide",
            salary=salary(job.get("minSalary"), job.get("maxSalary"), job.get("currency"), job.get("salaryPeriod")),
            employment=text(job.get("employmentType")),
            tags=join(job.get("seniority")),
            description=html_to_text(text(job.get("description"))),
            posted_at=iso_date(job.get("pubDate")),
            apply_url=text(job.get("applicationLink")),
        ))
    return result


KNOWN_PAGES_TO_STOP = 2


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for q in QUERIES:
        known_pages = 0  # fully known pages in a row
        for n in range(1, MAX_PAGE + 1):
            page = parse(ctx.http.get_json(URL.format(q=q, n=n)))
            # Judged before the page is yielded: the pipeline stores each posting as it comes,
            # so afterwards every item of the page would count as known.
            # The first item of a page may be pinned and old: it takes no part in the stop decision.
            rest = page[1:]
            fully_known = bool(rest) and all(ctx.is_known(NAME, v.source_id) for v in rest)
            any_fresh = any(is_fresh(v, ctx.cutoff) for v in rest)
            yield from unique_fresh(page, ctx.cutoff, seen)
            known_pages = known_pages + 1 if fully_known else 0
            if not page or not any_fresh or known_pages >= KNOWN_PAGES_TO_STOP:
                break
