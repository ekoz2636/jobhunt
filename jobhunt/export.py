"""HTML export of accepted postings.

All text here comes from strangers or from a model, so every value passes
through `_e` (HTML escaping) or `_link` (which runs `safe_link`) before it
reaches a file.
"""
import datetime
import html
import math
import os
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from jobhunt.config import Config
from jobhunt.store import Store, StoredVacancy

STORE_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"
_EMPLOYMENT_LABELS = {
    "full_time": "full-time",
    "contract": "контракт",
    "part_time": "part-time",
    "internship": "стажировка",
    "other": "другое",
}
_NO_SALARY = "не указана"
_UNSAFE_URL_CHARS = re.compile(r"[\s\x00-\x1f\x7f]")
_EMAIL = re.compile(r"[^\s@<>\"'?&%/]+@[^\s@<>\"'?&%/]+\.[^\s@<>\"'?&%/]+")


# ---------------------------------------------------------------- helpers

def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:  # an int too large for a float is no salary
        return None


def _facts_list(facts: dict, key: str) -> list:
    value = facts.get(key)
    return value if isinstance(value, list) else []


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def safe_link(url: str) -> str:
    """Return the stripped url if it is a plain http(s) link, else an empty string."""
    if not isinstance(url, str):
        return ""
    url = url.strip()
    if not url or _UNSAFE_URL_CHARS.search(url):
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not host:
        return ""
    return url


def _anchor(href: str, text: str) -> str:
    return f'<a href="{_e(href)}" target="_blank" rel="noopener noreferrer">{_e(text)}</a>'


def _link(url: str, text: str) -> str:
    """A link to url when safe_link accepts it, otherwise the text alone."""
    href = safe_link(url)
    return _anchor(href, text) if href else _e(text)


def _is_email(text: str) -> bool:
    return text.count("@") == 1 and _EMAIL.fullmatch(text) is not None


def _contact_html(contact: str) -> str:
    if safe_link(contact):
        return _link(contact, contact)
    if _is_email(contact):
        return _anchor("mailto:" + contact, contact)
    return _e(contact)


def _contacts(facts: dict) -> list[str]:
    found = (_text(c) for c in _facts_list(facts, "contacts") if isinstance(c, str))
    return [c for c in found if c]


def _employment(facts: dict) -> str:
    labels = []
    for item in _facts_list(facts, "employment"):
        if isinstance(item, str) and item.strip():
            labels.append(_EMPLOYMENT_LABELS.get(item.strip(), item.strip()))
    return ", ".join(labels) if labels else "не указана"


def _geo(sv: StoredVacancy) -> str:
    return _text(sv.facts.get("geo_note")) or _text(sv.vacancy.location)


def format_salary(facts: dict) -> str:
    low = _number(facts.get("salary_min_usd_month"))
    high = _number(facts.get("salary_max_usd_month"))
    if low is not None and high is not None:
        text = f"${int(low)}–{int(high)}/мес"
    elif low is not None:
        text = f"от ${int(low)}/мес"
    elif high is not None:
        text = f"до ${int(high)}/мес"
    else:
        text = _NO_SALARY
    note = _text(facts.get("salary_note"))
    return f"{text} · {note}" if note else text


# ------------------------------------------------------------------- HTML

_CSS = """
:root { color-scheme: light dark; --bg: #fff; --fg: #1d1f23; --muted: #646b75; --line: #d9dce1; --head: #f1f3f5; --link: #0b5cc2; --bad-bg: #ffe9e6; --bad-line: #c4301c; --bad-fg: #6b130a; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #16181c; --fg: #e4e6ea; --muted: #9aa1ab; --line: #343941; --head: #22262c; --link: #7db3ff; --bad-bg: #3d1a16; --bad-line: #ff8a78; --bad-fg: #ffd9d3; }
}
body { margin: 0; padding: 1rem; background: var(--bg); color: var(--fg); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
h1 { font-size: 1.25rem; margin: 0 0 .25rem; }
p.meta { margin: 0 0 1rem; color: var(--muted); }
a { color: var(--link); }
.problems { margin: 0 0 1rem; padding: .6rem .9rem; background: var(--bad-bg); color: var(--bad-fg); border: 1px solid var(--bad-line); border-left-width: .4rem; }
.problems h2 { font-size: 1rem; margin: 0 0 .3rem; }
.problems ul { margin: 0; padding-left: 1.2rem; }
.wrap { overflow: auto; max-height: calc(100vh - 6rem); border: 1px solid var(--line); }
table { width: 100%; border-collapse: collapse; }
th, td { padding: .45rem .6rem; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
th { position: sticky; top: 0; background: var(--head); white-space: nowrap; }
td.fit, td.date { white-space: nowrap; }
td.fit { font-weight: 600; text-align: right; }
td.contacts, td.summary { min-width: 14rem; }
.sub, .notes { color: var(--muted); font-size: .9em; }
details { margin-top: 1.5rem; }
summary { cursor: pointer; font-weight: 600; margin-bottom: .5rem; }
"""

_MAIN_HEAD = ("Оценка", "Вакансия", "Зарплата", "География", "Занятость", "Контакты", "Источник", "Дата", "Кратко")
_REJECTED_HEAD = ("Вакансия", "Компания", "Причина", "Источник")


def _row(cells: list[str]) -> str:
    return f'<tr>{"".join(cells)}</tr>'


def _table(head: tuple[str, ...], rows: list[str], css_class: str = "") -> str:
    cls = f' class="{css_class}"' if css_class else ""
    ths = "".join(f"<th>{_e(h)}</th>" for h in head)
    return f'<div class="wrap"><table{cls}><thead><tr>{ths}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _accepted_row(sv: StoredVacancy) -> str:
    v, facts = sv.vacancy, sv.facts
    contacts = [_contact_html(c) for c in _contacts(facts)]
    notes = list(dict.fromkeys(str(f) for f in sv.flags))
    summary = f"<div>{_e(_text(facts.get('summary')))}</div>"
    if notes:
        summary += f'<div class="notes">{_e("; ".join(notes))}</div>'
    cells = [
        f'<td class="fit">{_e(sv.fit)}</td>',
        f'<td>{_link(v.url, v.title)}<div class="sub">{_e(v.company)}</div></td>',
        f"<td>{_e(format_salary(facts))}</td>",
        f"<td>{_e(_geo(sv))}</td>",
        f"<td>{_e(_employment(facts))}</td>",
        f'<td class="contacts">{"<br>".join(contacts)}</td>',
        f"<td>{_e(v.source)}</td>",
        f'<td class="date">{_e(v.posted_at or "—")}</td>',
        f'<td class="summary">{summary}</td>',
    ]
    return _row(cells)


def _rejected_row(sv: StoredVacancy) -> str:
    v = sv.vacancy
    return _row([
        f"<td>{_link(v.url, v.title)}</td>",
        f"<td>{_e(v.company)}</td>",
        f"<td>{_e(sv.reason)}</td>",
        f"<td>{_e(v.source)}</td>",
    ])


def _problems_block(problems: Sequence[str]) -> str:
    if not problems:
        return ""
    items = "".join(f"<li>{_e(p)}</li>" for p in problems)
    return f'<div class="problems"><h2>Проблемы последнего запуска</h2><ul>{items}</ul></div>\n'


def _batch_label(batch: str) -> str:
    return datetime.datetime.strptime(batch, STORE_TIME_FORMAT).strftime("%Y-%m-%d %H:%M")


def render_html(accepted: list[StoredVacancy], rejected: list[StoredVacancy], generated_at: str, batch: str = "",
                problems: Sequence[str] = (), queued: int = 0, archive_link: bool = False) -> str:
    meta = f"Собрано {generated_at}"
    if batch:
        meta += f" · порция от {_batch_label(batch)}"
    meta += f" · вакансий: {len(accepted)}"
    if queued > 0:
        meta += f" · в очереди на проверку: {queued}"
    if accepted:
        body = _table(_MAIN_HEAD, [_accepted_row(sv) for sv in accepted], "main")
    else:
        body = "<p>Подходящих вакансий пока нет</p>"
    if rejected:
        body += (
            f"<details><summary>Отсеяно после проверки: {len(rejected)}</summary>"
            + _table(_REJECTED_HEAD, [_rejected_row(sv) for sv in rejected])
            + "</details>"
        )
    if archive_link:
        body += '<p class="meta"><a href="archive/">Прежние порции</a></p>'
    return (
        '<!DOCTYPE html>\n<html lang="ru">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="referrer" content="no-referrer">\n'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>Вакансии</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n"
        f"<h1>Подходящие вакансии</h1>\n<p class=\"meta\">{_e(meta)}</p>\n{_problems_block(problems)}{body}\n</body>\n</html>\n"
    )


# ----------------------------------------------------------------- export

def _replace_atomically(target: Path, write) -> None:
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        write(Path(tmp))
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_page(directory: Path, stem: str, page: str) -> None:
    _replace_atomically(directory / (stem + ".html"), lambda p: p.write_text(page, encoding="utf-8"))


def _worth_showing(accepted: list[StoredVacancy], min_fit: int) -> list[StoredVacancy]:
    """The rules reject a fit below min_fit; this keeps off the page what was accepted before they did."""
    return [sv for sv in accepted if sv.fit >= min_fit]


def export(store: Store, cfg: Config, now: datetime.datetime, problems: Sequence[str] = (), queued: int = 0) -> int:
    """Write the page; return how many accepted postings the new batch holds (0: no new batch).

    A batch is made when an accepted posting was never exported: it takes every unexported accepted and
    rejected posting, is frozen into out/archive/ and then becomes the page. Without one the page is
    rebuilt from the latest batch.
    """
    generated_at = now.strftime("%Y-%m-%d %H:%M")
    archive = cfg.out_dir / "archive"
    fresh = store.unexported("accepted")
    if fresh:
        stamp = now.strftime(STORE_TIME_FORMAT)
        rejected = store.unexported("rejected")
        archive.mkdir(parents=True, exist_ok=True)
        accepted = _worth_showing(fresh, cfg.min_fit)
        _write_page(archive, "vacancies-" + now.strftime("%Y-%m-%d-%H%M%S"),
                    render_html(accepted, rejected, generated_at, stamp))
    else:
        stamp = store.last_export()
        accepted = _worth_showing(store.exported_in("accepted", stamp), cfg.min_fit) if stamp else []
        rejected = store.exported_in("rejected", stamp) if stamp else []
    has_archive = archive.is_dir() and any(archive.iterdir())
    page = render_html(accepted, rejected, generated_at, stamp, problems, queued, has_archive)
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    _write_page(cfg.out_dir, "vacancies", page)
    if fresh:
        store.mark_exported([sv.id for sv in (*fresh, *rejected)], stamp)
    return len(fresh)
