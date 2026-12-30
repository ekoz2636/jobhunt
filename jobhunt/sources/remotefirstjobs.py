"""Remote First Jobs: PHP, full-stack and Go feeds of postings from companies' own career pages."""
import re
from collections.abc import Iterator

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, is_fresh, label, raise_if_failed, text
from jobhunt.sources.rss import parse_rss
from jobhunt.textutil import html_to_text, iso_date

NAME = "remotefirstjobs"
FEEDS = {"php": ("php",), "typescript_fullstack": ("fullstack",), "go": ("golang",)}
URL = "https://remotefirstjobs.com/rss/jobs/{feed}.rss"
_ARTICLE = re.compile(r"<article\b[^>]*>(.*?)</article>", re.IGNORECASE | re.DOTALL)
_HEADING = re.compile(r"<h2\b[^>]*>\s*Job Description\s*</h2>", re.IGNORECASE)


def parse_item(item: dict[str, str]) -> Vacancy:
    """The feed entry without its text: the feed holds only a teaser."""
    title, sep, company = label(item.get("title")).rpartition(" at ")
    if not sep:
        title, company = label(item.get("title")), ""
    link = text(item.get("link"))
    return Vacancy(
        source=NAME,
        source_id=text(item.get("guid")) or link,
        url=link,
        title=title,
        company=company,
        posted_at=iso_date(item.get("pubDate")),
    )


def page_text(page: str) -> str:
    """The text of the posting: the first <article> of its page, without the "Job Description" heading."""
    match = _ARTICLE.search(page)
    return html_to_text(_HEADING.sub("", match.group(1), count=1)) if match else ""


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    failed = 0
    items = (item for feed in ctx.queries(FEEDS) for item in parse_rss(ctx.http.get_text(URL.format(feed=feed))))
    for item in items:
        v = parse_item(item)
        if not v.source_id or v.source_id in seen or not is_fresh(v, ctx.cutoff) or ctx.is_known(NAME, v.source_id):
            continue
        seen.add(v.source_id)
        try:
            v.description = page_text(ctx.http.get_text(v.url))
        except HttpError:
            v.description = ""
        if not v.description:  # did not open, or its markup changed
            failed += 1  # not stored, so the next run tries again
            continue
        yield v
    raise_if_failed(failed, "posting pages did not open")
