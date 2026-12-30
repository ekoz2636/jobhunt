"""GetMatch: no working language filter, so the whole list is read and the local filter sorts it."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, label, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "getmatch"
PAGE_SIZE = 100
URL = "https://getmatch.ru/api/offers?offset={n}&limit=100"
SITE = "https://getmatch.ru"
MAX_PAGES = 10


def _location(offer: dict) -> str:
    items = offer.get("location_items") if isinstance(offer.get("location_items"), list) else []
    places = []
    for item in items:
        if isinstance(item, dict) and label(item.get("label")):
            fmt = label(item.get("format"))
            places.append(f"{label(item.get('label'))} ({fmt})" if fmt else label(item.get("label")))
    return "; ".join(places)


def parse(payload: object) -> list[Vacancy]:
    result = []
    for offer in job_list(payload, "offers"):
        company = offer.get("company") if isinstance(offer.get("company"), dict) else {}
        path = text(offer.get("url"))
        result.append(Vacancy(
            source=NAME,
            source_id=text(offer.get("id")),
            url=SITE + path if path.startswith("/") else path,
            title=label(offer.get("position")),
            company=label(company.get("name")),
            location=_location(offer),
            salary=label(offer.get("salary_description")),
            description=html_to_text(text(offer.get("description_html")) or text(offer.get("offer_description"))),
            posted_at=iso_date(offer.get("published_at")),
        ))
    return result


def _total(payload: object) -> int:
    meta = payload.get("meta") if isinstance(payload, dict) else None
    total = meta.get("total") if isinstance(meta, dict) else None
    return total if isinstance(total, int) and not isinstance(total, bool) else 0


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for page in range(MAX_PAGES):
        offset = page * PAGE_SIZE
        payload = ctx.http.get_json(URL.format(n=offset))
        yield from unique_fresh(parse(payload), ctx.cutoff, seen)
        if offset + PAGE_SIZE >= _total(payload):
            break
