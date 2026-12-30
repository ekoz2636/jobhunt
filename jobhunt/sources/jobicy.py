from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, join, label, salary, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "jobicy"
TAGS = ("php", "laravel", "symfony", "typescript", "golang")
URL = "https://jobicy.com/api/v2/remote-jobs?count=50&tag={tag}"


def parse(payload: object) -> list[Vacancy]:
    return [
        Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=text(job.get("url")),
            title=label(job.get("jobTitle")),
            company=label(job.get("companyName")),
            location=label(job.get("jobGeo")),
            salary=salary(job.get("salaryMin"), job.get("salaryMax"), job.get("salaryCurrency"),
                          job.get("salaryPeriod")),
            employment=join(job.get("jobType")),
            tags=join(job.get("jobLevel")),
            description=html_to_text(text(job.get("jobDescription"))),
            posted_at=iso_date(job.get("pubDate")),
        )
        for job in job_list(payload)
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for tag in TAGS:
        yield from unique_fresh(parse(ctx.http.get_json(URL.format(tag=tag))), ctx.cutoff, seen)
