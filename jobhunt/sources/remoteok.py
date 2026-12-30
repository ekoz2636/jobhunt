from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, join, label, salary, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "remoteok"
TAGS = ("php", "laravel", "symfony", "typescript", "golang")
URL = "https://remoteok.com/api?tag={tag}"


def _salary(job: dict) -> str:
    high = job.get("salary_max")
    if not isinstance(high, (int, float)) or isinstance(high, bool) or high <= 0:
        return ""
    return salary(job.get("salary_min"), high, "USD", "yearly")


def parse(payload: object) -> list[Vacancy]:
    # The first element of the real feed is a legal notice without "position": skipped.
    return [
        Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=text(job.get("url")),
            title=label(job.get("position")),
            company=label(job.get("company")),
            location=label(job.get("location")),
            salary=_salary(job),
            tags=join(job.get("tags")),
            description=html_to_text(text(job.get("description"))),
            posted_at=iso_date(job.get("date")),
            apply_url=text(job.get("apply_url")),
        )
        for job in job_list(payload, key=None)
        if job.get("position")
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for tag in TAGS:
        yield from unique_fresh(parse(ctx.http.get_json(URL.format(tag=tag))), ctx.cutoff, seen)
