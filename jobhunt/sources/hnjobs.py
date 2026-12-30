"""Hacker News job stories: the ads of YC startups (separate from the "Who is hiring?" threads)."""
import re
from collections.abc import Iterator

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, is_fresh, label, raise_if_failed, text
from jobhunt.textutil import html_to_text, iso_date

NAME = "hnjobs"
IDS_URL = "https://hacker-news.firebaseio.com/v0/jobstories.json"
ITEM_URL = "https://hacker-news.firebaseio.com/v0/item/{id}.json"
HN_URL = "https://news.ycombinator.com/item?id={id}"
_COMPANY = re.compile(r"^(.+?)\s+(?:\(YC\b|is hiring\b)", re.IGNORECASE)


def company_from_title(title: str) -> str:
    match = _COMPANY.match(title)
    return match.group(1).strip() if match else ""


def parse_item(item: dict) -> Vacancy:
    sid = text(item.get("id"))
    title = label(item.get("title"))
    return Vacancy(
        source=NAME,
        source_id=sid,
        url=text(item.get("url")) or HN_URL.format(id=sid),  # the outside link itself is never opened
        title=title,
        company=company_from_title(title),
        description=html_to_text(text(item.get("text"))),
        posted_at=iso_date(item.get("time")),
    )


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    ids = ctx.http.get_json(IDS_URL)
    if not isinstance(ids, list):
        raise ValueError("unexpected response shape")
    failed = 0
    seen: set[str] = set()
    for raw in ids:
        sid = text(raw)
        if not sid or sid in seen or ctx.is_known(NAME, sid):
            continue
        seen.add(sid)
        try:
            item = ctx.http.get_json(ITEM_URL.format(id=sid))
        except HttpError:
            failed += 1
            continue
        if not isinstance(item, dict) or item.get("type") != "job" or item.get("dead") or item.get("deleted"):
            continue
        v = parse_item(item)
        if is_fresh(v, ctx.cutoff):
            yield v
    raise_if_failed(failed, "не открылись объявления")
