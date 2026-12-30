"""Jobs by Workable: one search over every company that hires through Workable."""
from collections.abc import Iterator
from urllib.parse import quote

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, label, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "workable"
QUERIES = ("php", "laravel", "symfony", "full%20stack%20typescript", "golang")
URL = "https://jobs.workable.com/api/v1/jobs?query={q}&workplace=remote"
# Ordered by relevance, not by date: past the first pages the hits stop being about the query.
MAX_PAGES = 3


def parse(payload: object) -> list[Vacancy]:
    result = []
    for job in job_list(payload):
        company = job.get("company")
        locations = job.get("locations") if isinstance(job.get("locations"), list) else []
        sections = (job.get("description"), job.get("requirementsSection"), job.get("benefitsSection"))
        result.append(Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=text(job.get("url")),
            title=label(job.get("title")),
            company=label(company.get("title")) if isinstance(company, dict) else "",
            location=", ".join(label(p) for p in locations if text(p) and text(p) != "TELECOMMUTE"),
            employment=label(job.get("employmentType")),
            tags=label(job.get("department")),
            description="\n".join(s for s in (html_to_text(text(part)) for part in sections) if s),
            posted_at=iso_date(job.get("created")),
        ))
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for q in QUERIES:
        url = URL.format(q=q)
        for _ in range(MAX_PAGES):
            payload = ctx.http.get_json(url)
            yield from unique_fresh(parse(payload), ctx.cutoff, seen)
            token = text(payload.get("nextPageToken")) if isinstance(payload, dict) else ""
            if not token:
                break
            url = f"{URL.format(q=q)}&pageToken={quote(token, safe='')}"
