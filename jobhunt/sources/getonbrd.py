"""Get on Board: tech jobs in Latin America."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, join, label, salary, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "getonbrd"
QUERIES = ("php", "laravel", "symfony", "typescript", "golang")
URL = "https://www.getonbrd.com/api/v0/search/jobs?query={q}&per_page=100&expand=%5B%22company%22%5D"
_TEXT_FIELDS = ("description", "functions", "desirable", "benefits", "projects")


def _company(attributes: dict) -> str:
    data = (attributes.get("company") or {}).get("data") if isinstance(attributes.get("company"), dict) else None
    inner = data.get("attributes") if isinstance(data, dict) else None
    return label(inner.get("name")) if isinstance(inner, dict) else ""


def parse(payload: object) -> list[Vacancy]:
    result = []
    for job in job_list(payload, "data"):
        a = job.get("attributes") if isinstance(job.get("attributes"), dict) else {}
        links = job.get("links") if isinstance(job.get("links"), dict) else {}
        result.append(Vacancy(
            source=NAME,
            source_id=text(job.get("id")),
            url=text(links.get("public_url")),
            title=label(a.get("title")),
            company=_company(a),
            location="; ".join(p for p in (label(join(a.get("countries"))), label(a.get("remote_modality"))) if p),
            salary=salary(a.get("min_salary"), a.get("max_salary"), "USD", "month"),
            description="\n".join(s for s in (html_to_text(text(a.get(f))) for f in _TEXT_FIELDS) if s),
            posted_at=iso_date(a.get("published_at")),
        ))
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for q in QUERIES:
        yield from unique_fresh(parse(ctx.http.get_json(URL.format(q=q))), ctx.cutoff, seen)
