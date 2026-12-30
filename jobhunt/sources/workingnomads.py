from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, join, label, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "workingnomads"
URL = "https://www.workingnomads.com/api/exposed_jobs/"


def parse(payload: object) -> list[Vacancy]:
    return [
        Vacancy(
            source=NAME,
            source_id=text(job.get("url")),
            url=text(job.get("url")),
            title=label(job.get("title")),
            company=label(job.get("company_name")),
            location=label(job.get("location")),
            tags=join(job.get("tags")),
            description=html_to_text(text(job.get("description"))),
            posted_at=iso_date(job.get("pub_date")),
        )
        for job in job_list(payload, key=None)
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    yield from unique_fresh(parse(ctx.http.get_json(URL)), ctx.cutoff, set())
