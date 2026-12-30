"""Helpers shared by the source modules."""
import html
import json
import re
from html.parser import HTMLParser
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from jobhunt.filters import STACKS
from jobhunt.http import HttpError
from jobhunt.model import Vacancy

# What to type into the search of a board, by stack.
QUERIES = {"php": ("php", "laravel", "symfony"), "typescript_fullstack": ("typescript",), "go": ("golang",)}
# For the boards whose search understands a phrase.
PHRASE_QUERIES = {**QUERIES, "typescript_fullstack": ("full%20stack%20typescript",)}


@dataclass
class FetchContext:
    http: object  # anything with get_text(url) and get_json(url)
    cutoff: str  # YYYY-MM-DD; older postings are dropped
    is_known: Callable[[str, str], bool]  # (source, source_id) -> already stored?
    telegram_channels: tuple[str, ...] = ()  # channel names from the config
    today: str = ""  # YYYY-MM-DD
    store: object = None  # the Store, for sources that keep their own records
    stacks: tuple[str, ...] = STACKS  # the stacks to look for

    def queries(self, by_stack: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
        """The queries of the stacks that are switched on."""
        return tuple(q for stack in self.stacks for q in by_stack[stack])


def text(value: object) -> str:
    """Missing/null becomes "", never "None"."""
    return "" if value is None else str(value).strip()


def label(value: object) -> str:
    """`text` for a short display field: HTML entities decoded ("A &#038; B" -> "A & B")."""
    return html.unescape(text(value))


def join(value: object) -> str:
    """A list (or a plain string) of labels as "a, b"."""
    if isinstance(value, (list, tuple)):
        return ", ".join(s for s in (text(v) for v in value) if s)
    return text(value)


def number(value: object) -> str:
    """A positive number as text, otherwise ""."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return ""
    return str(int(value)) if value == int(value) else str(value)


def salary(low: object, high: object, *suffix: object) -> str:
    """"low-high suffix..." if at least one number is present, else ""; empty parts leave no gaps."""
    low_s, high_s = number(low), number(high)
    if not (low_s or high_s):
        return ""
    amount = f"{low_s}-{high_s}" if low_s and high_s else low_s or high_s
    return " ".join(p for p in [amount, *(text(s) for s in suffix)] if p)


def job_list(payload: object, key: str | None = "jobs") -> list[dict]:
    """The job dicts of a response; a response of the wrong shape raises ValueError.

    Items that are not dictionaries are skipped.
    """
    items = payload.get(key) if key and isinstance(payload, dict) else payload if key is None else None
    if not isinstance(items, list):
        raise ValueError("unexpected response shape")
    return [i for i in items if isinstance(i, dict)]


def is_fresh(vacancy: Vacancy, cutoff: str) -> bool:
    return not vacancy.posted_at or vacancy.posted_at >= cutoff


def unique_fresh(vacancies: Iterable[Vacancy], cutoff: str, seen: set[str]) -> Iterator[Vacancy]:
    """Yield vacancies not older than cutoff whose source_id is not in `seen` (updated in place)."""
    for v in vacancies:
        if v.source_id in seen or not is_fresh(v, cutoff):
            continue
        seen.add(v.source_id)
        yield v


def raise_if_failed(failed: int, what: str) -> None:
    """After a source has yielded everything it could: report the requests that failed, if any."""
    if failed > 0:
        raise HttpError(f"{what}: {failed}")


_LD_BLOCK = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.IGNORECASE | re.DOTALL)


def _ld_objects(value: object) -> Iterator[dict]:
    if isinstance(value, list):
        for item in value:
            yield from _ld_objects(item)
    elif isinstance(value, dict):
        yield value
        if isinstance(value.get("@graph"), list):
            yield from _ld_objects(value["@graph"])


def job_posting_ld(page: str) -> dict:
    """The first schema.org JobPosting in the page's JSON-LD blocks, or {} when there is none."""
    for block in _LD_BLOCK.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for obj in _ld_objects(data):
            if obj.get("@type") == "JobPosting":
                return obj
    return {}


class _ElementParser(HTMLParser):
    """Collects the inner markup of the first element whose class list holds `cls`."""

    def __init__(self, cls: str) -> None:
        super().__init__(convert_charrefs=False)
        self._cls = cls
        self._tag = ""  # tag of the open element, "" when none is open
        self._depth = 0  # nesting of that tag inside it
        self.done = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self._tag:
            self._depth += tag == self._tag
            self.parts.append(self.get_starttag_text() or "")
        elif not self.done and self._cls in (dict(attrs).get("class") or "").split():
            self._tag, self._depth = tag, 1

    def handle_startendtag(self, tag, attrs):
        if self._tag:
            self.parts.append(self.get_starttag_text() or "")

    def handle_endtag(self, tag):
        if not self._tag:
            return
        if tag == self._tag:
            self._depth -= 1
            if self._depth == 0:
                self._tag, self.done = "", True
                return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self._tag:
            self.parts.append(data)

    def handle_entityref(self, name):
        if self._tag:
            self.parts.append(f"&{name};")

    def handle_charref(self, name):
        if self._tag:
            self.parts.append(f"&#{name};")


def element_html(page: str, cls: str) -> str:
    """The inner markup of the first element with the class `cls`, or "" when the page has none."""
    parser = _ElementParser(cls)
    parser.feed(page)
    parser.close()
    return "".join(parser.parts)
