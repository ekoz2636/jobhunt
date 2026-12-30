"""Djinni: the PHP, Fullstack and Golang feeds, full text included."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, label, text, unique_fresh
from jobhunt.sources.rss import parse_rss
from jobhunt.textutil import html_to_text, iso_date

NAME = "djinni"
KEYWORDS = {"php": ("PHP",), "typescript_fullstack": ("Fullstack",), "go": ("Golang",)}
URL = "https://djinni.co/jobs/rss/?primary_keyword={keyword}"


def parse(xml: str) -> list[Vacancy]:
    return [
        Vacancy(
            source=NAME,
            source_id=text(item.get("guid")) or text(item.get("link")),
            url=text(item.get("link")),
            title=label(item.get("title")),
            tags=label(item.get("category")),
            description=html_to_text(item.get("description", "")),
            posted_at=iso_date(item.get("pubDate")),
        )
        for item in parse_rss(xml)
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for keyword in ctx.queries(KEYWORDS):
        yield from unique_fresh(parse(ctx.http.get_text(URL.format(keyword=keyword))), ctx.cutoff, seen)
