"""Hiring sites of companies (Breezy, Greenhouse, Lever, Ashby, Recruitee).

There is no search across companies on these sites, so the companies come from postings already in the
store: each name is tried as an address on every site, and what answered is remembered in the store.
"""
import datetime
import html
import re
import unicodedata
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

from jobhunt.http import HttpError
from jobhunt.model import Vacancy
from jobhunt.sources import lever
from jobhunt.sources._common import (FetchContext, element_html, is_fresh, job_list, job_posting_ld, label,
                                     raise_if_failed, text, unique_fresh)
from jobhunt.store import AtsProbe
from jobhunt.textutil import html_to_text, iso_date

NAME = "ats"
PROBE_COMPANIES_PER_RUN = 40
RECHECK_MISSING_DAYS = 30
UNKNOWN_RUNS = 3  # runs in a row without a clear answer, after which an address counts as missing
MAX_SLUG = 63  # the longest host label: Breezy and Recruitee put the address into the host name

SITES: dict[str, str] = {
    "breezy": "https://{slug}.breezy.hr/json",
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
    "recruitee": "https://{slug}.recruitee.com/api/offers/",
}

_LEGAL = frozenset({"inc", "llc", "ltd", "limited", "gmbh", "ag", "bv", "sro", "srl", "sa", "sas", "oy", "ab", "corp",
                    "corporation", "co", "plc", "pty", "as", "aps", "kg", "se", "nv", "llp", "ou"})
# Job boards that other boards show as the company: their own hiring boards list every trade, not one employer.
_NOT_EMPLOYERS = frozenset({"jobgether"})
_LEGAL_TAILS = (("sp", "z", "oo"),)  # endings of several words: Polish "Sp. z o.o."
_DOT_INSIDE = re.compile(r"(?<=[a-z0-9])[./](?=[a-z0-9])")  # "s.r.o", "b.v", "a/s" are one word each
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def company_key(name: str) -> str:
    """The name as plain lower-case ASCII words, without legal endings ("Captain Book Ltd." -> "captain book")."""
    stripped = name.strip()
    if stripped.startswith("[") and stripped.endswith("]"):  # a placeholder such as "[Hidden Company]"
        return ""
    ascii_name = unicodedata.normalize("NFKD", stripped).encode("ascii", "ignore").decode("ascii").lower()
    words = _NOT_ALNUM.sub(" ", _DOT_INSIDE.sub("", ascii_name)).split()
    while words:
        tail = next((t for t in _LEGAL_TAILS if len(words) > len(t) and tuple(words[-len(t):]) == t), None)
        if tail:
            del words[-len(tail):]
        elif words[-1] in _LEGAL:
            words.pop()
        else:
            break
    return " ".join(words)


def slugs(name: str) -> list[str]:
    """Addresses to try: the words run together and, for several words, joined by hyphens."""
    words = company_key(name).split()
    if not words:
        return []
    found = ["".join(words)] + (["-".join(words)] if len(words) > 1 else [])
    return [s for s in found if len(s) <= MAX_SLUG]


def _breezy(payload: object, company: str, ctx: FetchContext) -> tuple[list[Vacancy], int]:
    """Breezy lists no text: it is in the JobPosting markup of each posting page, opened for new fresh ones only."""
    result, failed = [], 0
    for job in job_list(payload, None):
        place = job.get("location") if isinstance(job.get("location"), dict) else {}
        details = place.get("remote_details") if isinstance(place.get("remote_details"), dict) else {}
        kind = job.get("type") if isinstance(job.get("type"), dict) else {}
        v = Vacancy(
            source="breezy",
            source_id=text(job.get("id")),
            url=text(job.get("url")),
            title=label(job.get("name")),
            company=company,
            location=" · ".join(p for p in (label(place.get("name")), "remote" if place.get("is_remote") is True else "",
                                            label(details.get("label"))) if p),
            salary=label(job.get("salary")),
            employment=label(kind.get("name")),
            posted_at=iso_date(job.get("published_date")),
        )
        if not v.source_id or not is_fresh(v, ctx.cutoff) or ctx.is_known(v.source, v.source_id):
            continue
        try:
            page = ctx.http.get_text(v.url)
        except HttpError:
            page = ""
        # Most pages carry JobPosting markup; some carry only the description block.
        description = text(job_posting_ld(page).get("description")) or element_html(page, "description")
        if not description:
            failed += 1  # not returned, so the next run tries again
            continue
        v.description = html_to_text(description)
        result.append(v)
    return result, failed


def _greenhouse(payload: object, company: str, ctx: FetchContext) -> tuple[list[Vacancy], int]:
    result = []
    for job in job_list(payload, "jobs"):
        place = job.get("location") if isinstance(job.get("location"), dict) else {}
        result.append(Vacancy(
            source="greenhouse",
            source_id=text(job.get("id")),
            url=text(job.get("absolute_url")),
            title=label(job.get("title")),
            company=company,
            location=label(place.get("name")),
            description=html_to_text(html.unescape(text(job.get("content")))),  # the HTML comes entity-encoded
            posted_at=iso_date(job.get("first_published") or job.get("updated_at")),
        ))
    return result, 0


def _lever(payload: object, company: str, ctx: FetchContext) -> tuple[list[Vacancy], int]:
    return lever.parse(payload, "lever", company), 0


def _ashby(payload: object, company: str, ctx: FetchContext) -> tuple[list[Vacancy], int]:
    result = []
    for job in job_list(payload, "jobs"):
        if job.get("isListed") is False:
            continue
        result.append(Vacancy(
            source="ashby",
            source_id=text(job.get("id")),
            url=text(job.get("jobUrl")),
            title=label(job.get("title")),
            company=company,
            location=" · ".join(p for p in (label(job.get("location")), label(job.get("workplaceType"))) if p),
            employment=label(job.get("employmentType")),
            description=text(job.get("descriptionPlain")) or html_to_text(text(job.get("descriptionHtml"))),
            posted_at=iso_date(job.get("publishedAt")),
        ))
    return result, 0


def _recruitee_date(value: object) -> str:
    match = _DATE.match(text(value))  # "2026-11-24 12:11:45 UTC"
    return match.group(0) if match else ""


def _recruitee(payload: object, company: str, ctx: FetchContext) -> tuple[list[Vacancy], int]:
    result = []
    for offer in job_list(payload, "offers"):
        parts = (html_to_text(text(offer.get("description"))), html_to_text(text(offer.get("requirements"))))
        result.append(Vacancy(
            source="recruitee",
            source_id=text(offer.get("id")),
            url=text(offer.get("careers_url")),
            title=label(offer.get("title")),
            company=company,
            location=" · ".join(p for p in (label(offer.get("location")),
                                            "remote" if offer.get("remote") is True else "") if p),
            employment=label(offer.get("employment_type_code")),
            description="\n".join(p for p in parts if p),
            posted_at=_recruitee_date(offer.get("published_at")),
        ))
    return result, 0


# Parse the list answer of a site: (postings, number of posting pages that failed to open).
# The company is the name kept in the store, so the usual company-and-title dedupe knows a posting
# that a job board has already brought in.
PARSERS: dict[str, Callable[[object, str, FetchContext], tuple[list[Vacancy], int]]] = {
    "breezy": _breezy,
    "greenhouse": _greenhouse,
    "lever": _lever,
    "ashby": _ashby,
    "recruitee": _recruitee,
}


def _pending(company: str, probes: dict[tuple[str, str, str], AtsProbe], recheck_before: str) -> list[tuple[str, str]]:
    """(site, slug) pairs of a company with no clear answer yet, or a "missing" answer older than the recheck."""
    key = company_key(company)
    result = []
    for slug in slugs(company):
        for site in SITES:
            probe = probes.get((key, site, slug))
            if probe is None or probe.result == "unknown" \
                    or (probe.result == "missing" and probe.checked_at < recheck_before):
                result.append((site, slug))
    return result


def _next_probe(before: AtsProbe | None, result: str, key: str, company: str, site: str, slug: str,
                today: str) -> AtsProbe:
    """What to remember after an answer. An unclear one keeps what was known (a found board stays found) and is
    counted; after UNKNOWN_RUNS of them in a row the address counts as missing and is rechecked in 30 days."""
    if result != "unknown":
        return AtsProbe(key, company, site, slug, result, today)
    failures = (before.failures if before else 0) + 1
    if failures >= UNKNOWN_RUNS:
        return AtsProbe(key, company, site, slug, "missing", today)
    kept = "found" if before and before.result == "found" else "unknown"
    return AtsProbe(key, company, site, slug, kept, today, failures)


def _read(ctx: FetchContext, site: str, slug: str, company: str) -> tuple[str, list[Vacancy], int]:
    """("found" | "missing" | "unknown", postings, number of posting pages that failed to open)."""
    try:
        payload = ctx.http.get_json(SITES[site].format(slug=slug))
        postings, bad_pages = PARSERS[site](payload, company, ctx)
    except HttpError as exc:
        return ("missing" if exc.status in (404, 410) else "unknown"), [], 0
    except ValueError:  # an answer that is not the site's list: a landing page, an error object
        return "unknown", [], 0
    return "found", postings, bad_pages


def _read_all(ctx: FetchContext, addresses: list[AtsProbe]) -> Iterator[tuple[AtsProbe, str, list[Vacancy], int]]:
    """Read the addresses, the sites side by side and each site one address at a time; answers keep the order.

    The threads only download and parse: the store belongs to the caller's thread.
    """
    pools = {site: ThreadPoolExecutor(max_workers=1) for site in SITES}
    try:
        answers = [(a, pools[a.site].submit(_read, ctx, a.site, a.slug, a.company)) for a in addresses]
        for address, answer in answers:
            yield address, *answer.result()
    finally:
        for pool in pools.values():
            pool.shutdown(cancel_futures=True)


def _new_addresses(ctx: FetchContext) -> list[AtsProbe]:
    """Addresses to try for companies without a clear answer yet, at most PROBE_COMPANIES_PER_RUN companies."""
    recheck_before = (datetime.date.fromisoformat(ctx.today)
                      - datetime.timedelta(days=RECHECK_MISSING_DAYS)).isoformat()
    probes = {(p.company_key, p.site, p.slug): p for p in ctx.store.ats_probes()}
    keys: set[str] = set()
    result: list[AtsProbe] = []
    probed = 0
    for company in ctx.store.companies(ctx.stacks[0]):
        if probed >= PROBE_COMPANIES_PER_RUN:
            break
        key = company_key(company)
        if not key or key in keys or key in _NOT_EMPLOYERS:
            continue
        keys.add(key)
        pending = _pending(company, probes, recheck_before)
        if not pending:
            continue
        probed += 1
        for site, slug in pending:
            before = probes.get((key, site, slug))
            result.append(AtsProbe(key, company, site, slug, "unknown", ctx.today, before.failures if before else 0))
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    store = ctx.store
    seen: set[str] = set()
    failed = 0  # reads of found boards and posting pages that failed: those are reported at the end

    def remember(before: AtsProbe, result: str) -> None:
        store.save_ats_probe(_next_probe(before, result, before.company_key, before.company, before.site,
                                         before.slug, ctx.today))

    found = [p for p in store.ats_probes() if p.result == "found"]
    for address, result, postings, bad_pages in _read_all(ctx, found):
        failed += bad_pages + (result == "unknown")
        remember(address, result)
        yield from unique_fresh(postings, ctx.cutoff, seen)

    # New companies: an unclear answer is retried in the next runs and is not an error of the source.
    for address, result, postings, bad_pages in _read_all(ctx, _new_addresses(ctx)):
        failed += bad_pages
        remember(address, result)
        yield from unique_fresh(postings, ctx.cutoff, seen)
    raise_if_failed(failed, "hiring sites did not answer")
