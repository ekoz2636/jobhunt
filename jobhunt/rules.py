"""Acceptance rules: turn model-extracted facts about a posting into a verdict."""
from dataclasses import dataclass

READABLE_LANGUAGES = ("english", "russian")


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str
    flags: tuple[str, ...]
    fit: int = 0  # the model's fit after the penalties of the rules


# What a posting says about Go experience -> the note next to an accepted Go role.
GO_NOTES = {"learn": "Go: можно без опыта", "basic": "Go: хватит базового уровня", "unclear": "Go: требования к опыту неясны"}


def _stack(facts: dict) -> tuple[str, str]:
    """(why the stack does not suit or "", the note about the stack or ""). PHP first: such a role needs no note."""
    if facts.get("php_role") is True:
        return "", ""
    if facts.get("ts_fullstack_role") is True:
        return "", "TypeScript fullstack"
    if facts.get("go_role") is True:
        note = GO_NOTES.get(str(facts.get("go_experience") or "unclear"))
        return ("", note) if note else ("Go: нужен коммерческий опыт", "")
    return "не тот стек", ""


def _hard_reason(facts: dict, salary_min_usd_month: int, employment: tuple[str, ...]) -> str:
    """Why the posting cannot be taken whatever its fit; "" when nothing stops it."""
    remote = facts.get("remote", "unclear")
    geo_ok = facts.get("geo_ok", "unclear")
    geo_note = facts.get("geo_note") or ""
    language = facts.get("language")
    posting_employment = list(facts.get("employment") or [])
    salary_max = facts.get("salary_max_usd_month")

    stack_reason = _stack(facts)[0]
    if stack_reason:
        return stack_reason
    if isinstance(language, str) and language not in READABLE_LANGUAGES:
        return "язык вакансии"
    if facts.get("ukraine") is True:
        return "Украина"
    if facts.get("cms_role") is True:
        return "CMS, не фреймворк"
    if facts.get("russia", False):
        return "РФ"
    if remote in ("hybrid", "onsite"):
        return "не удалёнка"
    if geo_ok == "no":
        return f"география: {geo_note}" if geo_note else "география"
    if posting_employment and not set(posting_employment) & set(employment):
        return "занятость: " + ", ".join(posting_employment)
    if salary_max is not None and salary_max < salary_min_usd_month:
        return f"зарплата ниже ${salary_min_usd_month}"
    if facts.get("seniority", "unclear") == "junior":
        return "junior"
    return ""


def decide(facts: dict, salary_min_usd_month: int, employment: tuple[str, ...], fit: int = 0,
           min_fit: int = 0, europe_penalty: int = 0) -> Verdict:
    """Apply the owner's criteria; never raises on missing keys (the stack fails closed).

    A role limited to Europe loses europe_penalty points of fit; a fit below min_fit after that is a rejection.
    """
    europe = facts.get("europe_only") is True
    europe_note = f"только Европа: −{europe_penalty}" if europe_penalty else "только Европа"
    if europe:
        fit = max(0, fit - europe_penalty)

    reason = _hard_reason(facts, salary_min_usd_month, employment)
    if reason:
        return Verdict(False, reason, (), fit)
    if fit < min_fit:
        low = f"оценка {fit} ниже {min_fit}"
        return Verdict(False, f"{low} ({europe_note})" if europe else low, (), fit)

    note = _stack(facts)[1]
    flags = [note] if note else []
    if facts.get("salary_min_usd_month") is None and facts.get("salary_max_usd_month") is None:
        flags.append("зарплата не указана")
    if facts.get("geo_ok", "unclear") == "unclear":
        flags.append("география неясна")
    if europe:
        flags.append(europe_note)
    if facts.get("remote", "unclear") == "unclear":
        flags.append("удалёнка неясна")
    if not list(facts.get("employment") or []):
        flags.append("занятость не указана")
    return Verdict(True, "", tuple(flags), fit)
