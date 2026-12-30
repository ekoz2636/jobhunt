"""WordPress Jobs (jobs.wordpress.net): the feed's content:encoded holds the full text."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, label, text, unique_fresh
from jobhunt.sources.rss import parse_rss
from jobhunt.textutil import html_to_text, iso_date

NAME = "wpjobs"
URL = "https://jobs.wordpress.net/feed/"


def parse(xml: str) -> list[Vacancy]:
    return [
        Vacancy(
            source=NAME,
            source_id=text(item.get("guid")) or text(item.get("link")),
            url=text(item.get("link")),
            title=label(item.get("title")),
            description=html_to_text(item.get("encoded") or item.get("description", "")),
            posted_at=iso_date(item.get("pubDate")),
        )
        for item in parse_rss(xml)
    ]


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    yield from unique_fresh(parse(ctx.http.get_text(URL)), ctx.cutoff, set())
