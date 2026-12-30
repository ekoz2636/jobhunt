from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, join, label, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "remotive"
URL = "https://remotive.com/api/remote-jobs?category=software-dev"


def parse(payload: object) -> list[Vacancy]:
    return [
        Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=text(job.get("url")),
            title=label(job.get("title")),
            company=label(job.get("company_name")),
            location=label(job.get("candidate_required_location")),
            salary=text(job.get("salary")),
            employment=text(job.get("job_type")),
            tags=join(job.get("tags")),
            description=html_to_text(text(job.get("description"))),
            posted_at=iso_date(job.get("publication_date")),
        )
        for job in job_list(payload)
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    yield from unique_fresh(parse(ctx.http.get_json(URL)), ctx.cutoff, set())
