"""Arbeitnow: jobs in Germany, newest first, no search."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, is_fresh, job_list, join, label, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "arbeitnow"
URL = "https://www.arbeitnow.com/api/job-board-api?page={n}"
MAX_PAGES = 10


def parse(payload: object) -> list[Vacancy]:
    result = []
    for job in job_list(payload, "data"):
        place = label(job.get("location"))
        result.append(Vacancy(
            source=NAME,
            source_id=text(job.get("slug")),
            url=text(job.get("url")),
            title=label(job.get("title")),
            company=label(job.get("company_name")),
            location=" · ".join(p for p in (place, "remote" if job.get("remote") is True else "") if p),
            employment=label(join(job.get("job_types"))),
            tags=label(join(job.get("tags"))),
            description=html_to_text(text(job.get("description"))),
            posted_at=iso_date(job.get("created_at")),
        ))
    return result


def _has_next(payload: object) -> bool:
    links = payload.get("links") if isinstance(payload, dict) else None
    return bool(isinstance(links, dict) and text(links.get("next")))


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for n in range(1, MAX_PAGES + 1):
        payload = ctx.http.get_json(URL.format(n=n))
        page = parse(payload)
        yield from unique_fresh(page, ctx.cutoff, seen)
        if not any(is_fresh(v, ctx.cutoff) for v in page) or not _has_next(payload):
            break
