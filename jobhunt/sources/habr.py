"""Habr Career: remote vacancies of the site's own search; the text is on each vacancy page."""
from collections.abc import Iterator

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources._common import (FetchContext, is_fresh, job_list, job_posting_ld, label, raise_if_failed,
                                     text)
from jobhunt.textutil import html_to_text, iso_date

NAME = "habr"
QUERIES = ("php", "laravel", "symfony", "typescript", "golang")
URL = "https://career.habr.com/api/frontend/vacancies?q={q}&remote=true&page={n}"
SITE = "https://career.habr.com"
MAX_PAGES = 5


def _titles(value: object) -> list[str]:
    items = value if isinstance(value, list) else []
    return [label(i.get("title")) for i in items if isinstance(i, dict) and label(i.get("title"))]


def parse(payload: object) -> list[Vacancy]:
    """The list entries, without text."""
    result = []
    for item in job_list(payload, "list"):
        company = item.get("company") if isinstance(item.get("company"), dict) else {}
        pay = item.get("salary") if isinstance(item.get("salary"), dict) else {}
        published = item.get("publishedDate") if isinstance(item.get("publishedDate"), dict) else {}
        places = ", ".join(_titles(item.get("locations")))
        result.append(Vacancy(
            source=NAME,
            source_id=text(item.get("id")),
            url=SITE + text(item.get("href")),
            title=label(item.get("title")),
            company=label(company.get("title")),
            location=" · ".join(p for p in (places, "remote" if item.get("remoteWork") is True else "") if p),
            salary=label(pay.get("formatted")),
            employment=label(item.get("employment")),
            tags=", ".join(_titles(item.get("skills"))),
            posted_at=iso_date(published.get("date")),
        ))
    return result


def _total_pages(payload: object) -> int:
    meta = payload.get("meta") if isinstance(payload, dict) else None
    total = meta.get("totalPages") if isinstance(meta, dict) else None
    return total if isinstance(total, int) and not isinstance(total, bool) else 1


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    failed = 0
    for q in QUERIES:
        for n in range(1, MAX_PAGES + 1):
            payload = ctx.http.get_json(URL.format(q=q, n=n))
            for v in parse(payload):
                if not v.source_id or v.source_id in seen or not is_fresh(v, ctx.cutoff) \
                        or ctx.is_known(NAME, v.source_id):
                    continue
                seen.add(v.source_id)
                try:
                    description = text(job_posting_ld(ctx.http.get_text(v.url)).get("description"))
                except HttpError:
                    description = ""
                if not description:
                    failed += 1  # not stored, so the next run tries again
                    continue
                v.description = html_to_text(description)
                yield v
            if n >= _total_pages(payload):
                break
    raise_if_failed(failed, "не открылись страницы вакансий")
