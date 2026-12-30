"""Acceptance rules: turn model-extracted facts about a posting into a verdict."""
from dataclasses import dataclass

from jobhunt.filters import Filters
from jobhunt.prefilter import NO_STACK


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str
    flags: tuple[str, ...]
    fit: int = 0  # the model's fit after the penalties of the rules


# What a posting says about Go experience -> the note next to an accepted Go role, or the reason of a rejection.
GO_NOTES = {"learn": "Go: no experience needed", "basic": "Go: basic level is enough",
            "unclear": "Go: experience requirements unclear", "required": "Go: commercial experience required"}


def _stack(facts: dict, filters: Filters) -> tuple[str, str]:
    """(why the stack does not suit or "", the note about the stack or ""). PHP first: such a role needs no note."""
    if "php" in filters.stacks and facts.get("php_role") is True:
        return "", ""
    if "typescript_fullstack" in filters.stacks and facts.get("ts_fullstack_role") is True:
        return "", "TypeScript fullstack"
    if "go" in filters.stacks and facts.get("go_role") is True:
        experience = str(facts.get("go_experience") or "unclear")
        note = GO_NOTES.get(experience, GO_NOTES["required"])
        return ("", note) if experience in filters.go_experience else (note, "")
    return NO_STACK, ""


def _hard_reason(facts: dict, filters: Filters) -> str:
    """Why the posting cannot be taken whatever its fit; "" when nothing stops it."""
    remote = facts.get("remote", "unclear")
    geo_ok = facts.get("geo_ok", "unclear")
    geo_note = facts.get("geo_note") or ""
    language = facts.get("language")
    posting_employment = list(facts.get("employment") or [])
    salary_max = facts.get("salary_max_usd_month")

    stack_reason = _stack(facts, filters)[0]
    if stack_reason:
        return stack_reason
    if isinstance(language, str) and language not in filters.languages:
        return "posting language"
    if "ukraine" in filters.reject and facts.get("ukraine") is True:
        return "Ukraine"
    if "cms_roles" in filters.reject and facts.get("cms_role") is True:
        return "CMS, no framework"
    if "russian_employers" in filters.reject and facts.get("russia", False):
        return "Russian employer"
    if filters.remote_only and remote in ("hybrid", "onsite"):
        return "not remote"
    if geo_ok == "no":
        return f"location: {geo_note}" if geo_note else "location"
    if posting_employment and not set(posting_employment) & set(filters.employment):
        return "employment: " + ", ".join(posting_employment)
    if salary_max is not None and salary_max < filters.salary_min_usd_month:
        return f"salary below ${filters.salary_min_usd_month}"
    if "junior" in filters.reject and facts.get("seniority", "unclear") == "junior":
        return "junior"
    return ""


def decide(facts: dict, filters: Filters, fit: int = 0) -> Verdict:
    """Apply the owner's criteria; never raises on missing keys (the stack fails closed).

    A role limited to Europe loses europe_penalty points of fit; a fit below min_fit after that is a rejection.
    """
    min_fit, europe_penalty = filters.min_fit, filters.europe_penalty
    europe = facts.get("europe_only") is True
    europe_note = f"Europe only: −{europe_penalty}" if europe_penalty else "Europe only"
    if europe:
        fit = max(0, fit - europe_penalty)

    reason = _hard_reason(facts, filters)
    if reason:
        return Verdict(False, reason, (), fit)
    if fit < min_fit:
        low = f"fit {fit} below {min_fit}"
        return Verdict(False, f"{low} ({europe_note})" if europe else low, (), fit)

    note = _stack(facts, filters)[1]
    flags = [note] if note else []
    if facts.get("salary_min_usd_month") is None and facts.get("salary_max_usd_month") is None:
        flags.append("salary not stated")
    if facts.get("geo_ok", "unclear") == "unclear":
        flags.append("location unclear")
    if europe:
        flags.append(europe_note)
    remote = facts.get("remote", "unclear")
    if remote == "unclear":
        flags.append("remote unclear")
    elif remote in ("hybrid", "onsite"):  # accepted only without remote_only
        flags.append(remote)
    if not list(facts.get("employment") or []):
        flags.append("employment not stated")
    return Verdict(True, "", tuple(flags), fit)
