import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, join, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

WWR_NAME = "wwr"
WWR_URL = "https://weworkremotely.com/remote-jobs.rss"
JOBSPRESSO_NAME = "jobspresso"
JOBSPRESSO_URL = "https://jobspresso.co/?feed=job_feed&search_keywords={q}"
JOBSPRESSO_QUERIES = ("php", "laravel", "symfony", "typescript", "golang")


def parse_rss(xml: str) -> list[dict[str, str]]:
    """One dict per <item>: child tag name without namespace -> text (repeats joined by ", ").

    Raises ValueError for XML that does not parse and for XML that declares entities.
    """
    if "<!ENTITY" in xml:  # feeds are untrusted: no entity declarations
        raise ValueError("feed declares entities")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError(f"feed is not valid XML: {exc}") from exc
    items = []
    for item in root.iter("item"):
        fields: dict[str, list[str]] = {}
        for child in item:
            if not isinstance(child.tag, str):
                continue
            value = (child.text or "").strip()
            if value:
                fields.setdefault(child.tag.rpartition("}")[2], []).append(value)
        items.append({key: ", ".join(values) for key, values in fields.items()})
    return items


def _wwr(item: dict[str, str]) -> Vacancy:
    company, sep, title = item.get("title", "").partition(": ")
    if not sep:
        company, title = "", item.get("title", "")
    link = text(item.get("link"))
    return Vacancy(
        source=WWR_NAME,
        source_id=text(item.get("guid")) or link,
        url=link,
        title=title,
        company=company,
        location=join([item.get("region"), item.get("country")]),
        employment=text(item.get("type")),
        tags=join([item.get("skills"), item.get("category")]),
        description=html_to_text(item.get("description", "")),
        posted_at=iso_date(item.get("pubDate")),
    )


def _jobspresso(item: dict[str, str]) -> Vacancy:
    link = text(item.get("link"))
    return Vacancy(
        source=JOBSPRESSO_NAME,
        source_id=text(item.get("guid")) or link,
        url=link,
        title=text(item.get("title")),
        company=text(item.get("company")),
        location=text(item.get("location")),
        salary=text(item.get("salary")),
        employment=text(item.get("job_category")),  # the feed's job_type and job_category names are swapped
        tags=text(item.get("job_type")),
        description=html_to_text(item.get("encoded") or item.get("description", "")),
        posted_at=iso_date(item.get("pubDate")),
    )


def _fetch_feeds(ctx: FetchContext, urls: list[str], build: Callable[[dict[str, str]], Vacancy]) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for url in urls:
        yield from unique_fresh((build(i) for i in parse_rss(ctx.http.get_text(url))), ctx.cutoff, seen)


def fetch_wwr(ctx: FetchContext) -> Iterator[Vacancy]:
    return _fetch_feeds(ctx, [WWR_URL], _wwr)


def fetch_jobspresso(ctx: FetchContext) -> Iterator[Vacancy]:
    return _fetch_feeds(ctx, [JOBSPRESSO_URL.format(q=q) for q in JOBSPRESSO_QUERIES], _jobspresso)
