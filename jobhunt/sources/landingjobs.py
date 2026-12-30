"""Landing.jobs: tech jobs in Portugal; the list is not ordered by date."""
import re
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, label, salary, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "landingjobs"
PAGE_SIZE = 50
URL = "https://landing.jobs/api/v1/jobs?limit=50&offset={n}"
MAX_PAGES = 20
_COMPANY = re.compile(r"/at/([^/?#]+)/")
_TEXT_FIELDS = ("role_description", "main_requirements", "nice_to_have", "perks")


def _location(job: dict) -> str:
    places = []
    for loc in job.get("locations") if isinstance(job.get("locations"), list) else []:
        if isinstance(loc, dict):
            place = " ".join(p for p in (label(loc.get("city")), label(loc.get("country_code"))) if p)
            if place:
                places.append(place)
    return " · ".join(p for p in (", ".join(places), "remote" if job.get("remote") is True else "") if p)


def parse(payload: object) -> list[Vacancy]:
    result = []
    for job in job_list(payload, None):
        url = text(job.get("url"))
        company = _COMPANY.search(url)
        result.append(Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=url,
            title=label(job.get("title")),
            company=company.group(1) if company else "",
            location=_location(job),
            salary=salary(job.get("gross_salary_low"), job.get("gross_salary_high"), job.get("currency_code"), "year"),
            employment=label(job.get("type")),
            description="\n".join(s for s in (html_to_text(text(job.get(f))) for f in _TEXT_FIELDS) if s),
            posted_at=iso_date(job.get("published_at")),
        ))
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for page in range(MAX_PAGES):
        jobs = parse(ctx.http.get_json(URL.format(n=page * PAGE_SIZE)))
        if not jobs:
            break
        yield from unique_fresh(jobs, ctx.cutoff, seen)
