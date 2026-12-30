"""Public Telegram channels, read through their web preview t.me/s/<channel>."""
import re
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "telegram"
URL = "https://t.me/s/{channel}"
POST_URL = "https://t.me/{post}"
TITLE_LIMIT = 120
_CHANNEL = re.compile(r"^[A-Za-z0-9_]{5,32}$")
_POST = re.compile(r'<div class="tgme_widget_message\b[^"]*"[^>]*\bdata-post="([^"]+)"')
_TEXT = re.compile(r'<div class="tgme_widget_message_text\b[^"]*"[^>]*>(.*?)</div>', re.DOTALL)
_TIME = re.compile(r'<time\b[^>]*\bdatetime="([^"]+)"')
# "Company name: Reiz Tech" and the like, as structured channels write them.
_FIELD = re.compile(r"^\s*(company name|title|salary|location)\s*:\s*(.+?)\s*$", re.IGNORECASE)


def _post(post: str, chunk: str) -> Vacancy | None:
    body = _TEXT.search(chunk)
    description = html_to_text(body.group(1)) if body else ""
    if not description:
        return None
    fields = {}
    for line in description.split("\n"):
        match = _FIELD.match(line)
        if match:
            fields.setdefault(match.group(1).lower(), match.group(2))
    posted = _TIME.search(chunk)
    return Vacancy(
        source=NAME,
        source_id=post,
        url=POST_URL.format(post=post),
        title=fields.get("title") or description.split("\n", 1)[0][:TITLE_LIMIT],
        company=fields.get("company name", ""),
        location=fields.get("location", ""),
        salary=fields.get("salary", ""),
        description=description,
        posted_at=iso_date(posted.group(1)) if posted else "",
    )


def parse(html: str, channel: str) -> list[Vacancy]:
    """Posts of one channel page that carry text; `channel` names the page, posts keep their own ids."""
    starts = [(m.start(), text(m.group(1))) for m in _POST.finditer(html)]
    result = []
    for i, (start, post) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(html)
        v = _post(post, html[start:end]) if post else None
        if v is not None:
            result.append(v)
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    bad = []
    for channel in ctx.telegram_channels:
        if not _CHANNEL.match(channel):
            bad.append(channel)  # never put into a URL
            continue
        yield from unique_fresh(parse(ctx.http.get_text(URL.format(channel=channel)), channel), ctx.cutoff, seen)
    if bad:
        raise ValueError(f"недопустимое имя канала: {bad[0]!r}")
