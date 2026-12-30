from collections.abc import Iterator
from html.parser import HTMLParser
from urllib.parse import urljoin

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "larajobs"
BASE = "https://larajobs.com"
LIST_URL = BASE + "/"
MAX_DETAIL_FAILURES = 3  # consecutive detail-page failures before giving up

_OFFICE_LABELS = frozenset({"onsite", "hybrid"})  # workplace labels of rows that are not remote jobs

_FIELDS = ("job-title", "job-meta", "job-workplace", "job-remote-countries", "salary-amount", "salary-period")


def _clean(parts: list[str]) -> str:
    return " ".join("".join(parts).split())


class _ListParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self._row: dict | None = None
        self._spans: list[frozenset[str]] = []  # class tokens of the open <span>s inside a row

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = frozenset((attributes.get("class") or "").split())
        if tag == "a" and "job-row" in classes:
            self._row = {"href": attributes.get("href") or "", "date": "", **{f: [] for f in _FIELDS}}
            self._spans = []
        elif self._row is None:
            return
        elif tag == "span":
            self._spans.append(classes)
        elif tag == "time" and "job-age" in classes:
            self._row["date"] = attributes.get("datetime") or ""

    def handle_endtag(self, tag):
        if self._row is None:
            return
        if tag == "span" and self._spans:
            self._spans.pop()
        elif tag == "a":
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._row is None or any("featured-pill" in s for s in self._spans):
            return
        for classes in reversed(self._spans):
            field = next((f for f in _FIELDS if f in classes), None)
            if field:
                self._row[field].append(data)
                return


def parse_list(html: str) -> list[Vacancy]:
    parser = _ListParser()
    parser.feed(html)
    parser.close()
    result = []
    for row in parser.rows:
        if not row["href"]:
            continue
        company, *employment = (p.strip() for p in _clean(row["job-meta"]).split(" · "))
        location = "; ".join(p for p in (_clean(row["job-workplace"]), _clean(row["job-remote-countries"])) if p)
        salary = " ".join(p for p in (_clean(row["salary-amount"]), _clean(row["salary-period"])) if p)
        result.append(Vacancy(
            source=NAME,
            source_id=row["href"],
            url=BASE + row["href"],
            title=_clean(row["job-title"]),
            company=company,
            location=location,
            salary=salary,
            employment=", ".join(p for p in employment if p),
            posted_at=iso_date(row["date"]),
        ))
    return result


class DetailError(ValueError):
    """The vacancy page does not have the expected markup (maintenance page, redesign)."""


class _DetailParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._desc_tag = ""  # tag of the open job-description element, "" when none is open
        self._desc_depth = 0  # nesting of that tag inside it
        self.desc_done = False
        self.description: list[str] = []  # markup of the first job-description element
        self.apply_url = ""

    def _emit(self, text: str) -> None:
        if self._desc_tag:
            self.description.append(text)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a" and not self.apply_url:
            href = attributes.get("href") or ""
            if "button-primary" in (attributes.get("class") or "").split() and href.endswith("/apply"):
                self.apply_url = urljoin(BASE + "/", href)
        if self._desc_tag:
            if tag == self._desc_tag:
                self._desc_depth += 1
        elif not self.desc_done and "job-description" in (attributes.get("class") or "").split():
            self._desc_tag, self._desc_depth = tag, 1
            return
        self._emit(self.get_starttag_text() or "")

    def handle_startendtag(self, tag, attrs):
        self._emit(self.get_starttag_text() or "")

    def handle_endtag(self, tag):
        if self._desc_tag and tag == self._desc_tag:
            self._desc_depth -= 1
            if self._desc_depth == 0:
                self._desc_tag, self.desc_done = "", True
                return
        self._emit(f"</{tag}>")

    def handle_data(self, data):
        self._emit(data)

    def handle_entityref(self, name):
        self._emit(f"&{name};")

    def handle_charref(self, name):
        self._emit(f"&#{name};")


def parse_detail(html: str) -> tuple[str, str]:
    """(description, absolute apply link) of a vacancy page; the link is "" when there is none.

    The description is the job-description element. A page without one, or whose element is
    never closed, is not a vacancy page that can be trusted: DetailError.
    """
    parser = _DetailParser()
    parser.feed(html)
    parser.close()
    if not parser.desc_done:
        raise DetailError("no job-description element on the page" if not parser._desc_tag
                          else "job-description element is not closed")
    return html_to_text("".join(parser.description)), parser.apply_url


def _is_office(vacancy: Vacancy) -> bool:
    label = vacancy.location.split(";")[0]  # the workplace label comes first in the location
    return "".join(c for c in label.lower() if c.isalnum()) in _OFFICE_LABELS


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    failures = 0
    rows = parse_list(ctx.http.get_text(LIST_URL))
    if not rows:
        raise ValueError("no job rows on the list page")
    for vacancy in unique_fresh(rows, ctx.cutoff, seen):
        if ctx.is_known(NAME, vacancy.source_id):
            continue
        if _is_office(vacancy):
            continue
        if vacancy.url.endswith("/apply"):  # no detail page: the link goes to the employer's own site
            vacancy.apply_url = vacancy.url
            yield vacancy
            continue
        try:
            page = ctx.http.get_text(vacancy.url)
            description, apply_url = parse_detail(page)
        except (HttpError, DetailError):
            failures += 1
            if failures >= MAX_DETAIL_FAILURES:
                raise
            continue  # not yielded, so the next run retries it
        failures = 0
        vacancy.description, vacancy.apply_url = description, apply_url
        yield vacancy
