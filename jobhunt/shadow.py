"""Local rules on trial: what each would have dropped before the model, checked against the model's verdicts.

A rule drops nothing until its name is in `drop_rules` of the config. The report needs no records of its own:
the store keeps the text and the verdict of every posting, so the rules are run over those.
"""
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from jobhunt.model import Vacancy
from jobhunt.prefilter import mentions_go, mentions_php
from jobhunt.store import StoredVacancy

# The rules were picked on verdicts made before this moment: only later ones are evidence.
# Move it forward whenever a rule changes.
SINCE = "2026-12-22T07:00:00"
# No loss among n accepted postings means a loss rate under 3/n (95% confidence): 100 of them give 3%.
ENOUGH_ACCEPTED = 100

# Any sign that the backend may be in TypeScript or JavaScript.
_NODE = re.compile(
    r"\bnode|\bnest\.?js|\bexpress\b|\bexpress\.?js|\bnext\.?js|\bnuxt|\bremix\b|\bfastify|\bkoa\b|\bhono\b|\badonis"
    r"|\bbun\b|\bdeno\b|\btrpc\b|\bprisma\b|\btypeorm\b"
    r"|\b(?:typescript|javascript|ts|js)[ -]+(?:back[ -]?end|server|services?|api|full[ -]?stack|monorepo)"
    r"|\b(?:back[ -]?end|server|full[ -]?stack|end[ -]to[ -]end)[^.\n]{0,40}\b(?:typescript|javascript)", re.IGNORECASE)
_SCRIPT_TITLE = re.compile(r"typescript|javascript|\bnode|\bjs\b|\bts\b", re.IGNORECASE)
_OTHER_BACKEND = re.compile(
    r"\bpython\b|\bdjango\b|\bfastapi\b|\bflask\b|\bjava\b|\bspring\b|\bkotlin\b|\.net\b|\bc#|\bruby\b|\brails\b"
    r"|\bscala\b|\belixir\b|\brust\b", re.IGNORECASE)

_GO = r"\b(?:Go|Golang|GoLang|GO)\b"
_GO_REQUIRED = re.compile(
    r"\d\+?\s*(?i:years|yrs)[^.\n]{0,60}" + _GO
    + r"|\b(?i:strong|expert|deep|proven|solid|extensive|advanced|proficien\w+)[^.\n]{0,50}" + _GO
    + r"|(?i:опыт)[^.\n]{0,50}" + _GO + r"[^.\n]{0,30}(?i:от|лет|год)|(?i:\bот|более)\s*\d[^.\n]{0,40}" + _GO)
# Deliberately wide: any such word anywhere leaves the posting to the model.
_LEARN = re.compile(
    r"\blearn|willing|\bsimilar\b|\banother\b|\bor other\b|\bequivalent\b|nice[ -]to[ -]have|\bplus\b|bonus|preferred"
    r"|familiar|\bbasic|transition|переход|переуч|изуч|осво|плюсом|желани|готовност|базов|друг(?:ой|их|ого)", re.IGNORECASE)

_OFFICE = re.compile(r"\bhybrid\b|\bon-?site\b|\bin-office\b", re.IGNORECASE)
_REMOTE = re.compile(r"remote|удал[её]н|anywhere|worldwide", re.IGNORECASE)


def _php(v: Vacancy) -> bool:
    return mentions_php(v.title) or mentions_php(v.description)


def other_backend(v: Vacancy) -> bool:
    """Full-stack with another backend language named and no sign of Node.js; neither PHP nor Go."""
    text = v.title + "\n" + v.description
    return (not _php(v) and not mentions_go(v.title, v.description) and not _SCRIPT_TITLE.search(v.title)
            and not _NODE.search(text) and _OTHER_BACKEND.search(text) is not None)


def go_required(v: Vacancy) -> bool:
    """Go with firm experience asked for and no hint that it can be learned; neither PHP nor TypeScript."""
    text = v.title + "\n" + v.description
    return (not _php(v) and mentions_go(v.title, v.description) and "typescript" not in text.lower()
            and _GO_REQUIRED.search(v.description) is not None and not _LEARN.search(text))


def office_label(v: Vacancy) -> bool:
    """The title or the location line says hybrid or on-site, and neither says remote."""
    label = v.title + "\n" + v.location
    return _OFFICE.search(label) is not None and not _REMOTE.search(label)


@dataclass(frozen=True)
class Rule:
    matches: Callable[[Vacancy], bool]
    reason: str  # why the posting was dropped, for the page


RULES: dict[str, Rule] = {
    "other_backend": Rule(other_backend, "backend not on Node.js"),
    "go_required": Rule(go_required, "Go: commercial experience required"),
    "office_label": Rule(office_label, "not remote"),
}


def dropped_by(v: Vacancy, names: Iterable[str]) -> str:
    """The reason of the first of the named rules that drops the posting, or ""."""
    return next((f"rule {name}: {RULES[name].reason}" for name in names if RULES[name].matches(v)), "")


def report(judged: list[StoredVacancy], queue: list[StoredVacancy], enabled: Iterable[str] = ()) -> str:
    """What the rules would have done with the postings the model has judged."""
    fresh = [s for s in judged if s.decided_at >= SINCE]
    accepted = sum(1 for s in fresh if s.status == "accepted")
    lines = [f"Judged by the model since {SINCE[:16].replace('T', ' ')}: {len(fresh)}, accepted of them: {accepted}",
             f"Before that (the rules were picked on this data): {len(judged) - len(fresh)}"]
    for name, rule in RULES.items():
        hits = [s for s in judged if rule.matches(s.vacancy)]
        new = [s for s in hits if s.decided_at >= SINCE]
        lost, old_lost = ([s for s in group if s.status == "accepted"] for group in (new, hits))
        if old_lost:
            state = "DO NOT ENABLE: loses accepted postings"
        elif accepted < ENOUGH_ACCEPTED:
            state = f"too early to tell: accepted {accepted} of {ENOUGH_ACCEPTED}"
        else:
            state = "may be enabled: no losses"
        lines += ["", f"{name} ({rule.reason}){' [enabled]' if name in enabled else ''}: {state}",
                  f"  would have dropped of the new ones: {len(new)}, accepted by the model among them: {len(lost)}",
                  f"  over all time: {len(hits)}, accepted by the model among them: {len(old_lost)}",
                  f"  waiting now: {sum(1 for s in queue if rule.matches(s.vacancy))}"]
        lines += [f"  loss: {s.vacancy.title} ({s.fit}) {s.vacancy.url}" for s in old_lost]
    return "\n".join(lines)
