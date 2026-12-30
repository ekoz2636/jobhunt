"""The search filters: what the owner of the search edits in filters.toml instead of the code."""
import tomllib
from dataclasses import dataclass
from pathlib import Path

STACKS = ("php", "typescript_fullstack", "go")
GO_EXPERIENCE = ("learn", "basic", "unclear", "required")
LANGUAGES = ("english", "russian")
REJECT = ("russian_employers", "ukraine", "cms_roles", "junior")
EMPLOYMENT = ("full_time", "contract", "part_time", "internship", "other")


class SettingsError(ValueError):
    """A settings file that cannot be used; the message is for the person who wrote it."""


@dataclass(frozen=True, kw_only=True)
class Filters:
    max_age_days: int = 30
    salary_min_usd_month: int = 0
    employment: tuple[str, ...] = ("full_time", "contract")
    allowed_countries: tuple[str, ...] = ()  # empty: the model is told any country
    min_fit: int = 0  # a fit below it is a rejection, and such a posting is never on the page
    europe_penalty: int = 0  # points of fit a role limited to Europe loses
    candidate_notes: tuple[str, ...] = ()  # facts about the candidate the CV does not tell, for the prompt
    drop_rules: tuple[str, ...] = ()  # names from shadow.RULES that drop postings before the model
    summary_language: str = "English"  # the language of what the model writes for the page
    stacks: tuple[str, ...] = STACKS  # in the order of STACKS
    go_experience: tuple[str, ...] = ("learn", "basic", "unclear")  # what a Go role may ask for
    languages: tuple[str, ...] = LANGUAGES  # of the postings
    remote_only: bool = True
    reject: tuple[str, ...] = ()  # names from REJECT that are switched on


def _number(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SettingsError(f"{name} must be a whole number, zero or more")
    return value


def _switch(name: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{name} must be true or false")
    return value


def _text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{name} must be a non-empty text in quotes")
    return value.strip()


def _names(name: str, value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise SettingsError(f"{name} must be a list of texts in quotes")
    return tuple(value)


def _choices(allowed: tuple[str, ...]):
    def read(name: str, value: object) -> tuple[str, ...]:
        chosen = _names(name, value)
        unknown = [v for v in chosen if v not in allowed]
        if unknown or not chosen:
            wrong = f"has an unknown value {unknown[0]!r}" if unknown else "is empty"
            raise SettingsError(f"{name} {wrong}; possible values: {', '.join(allowed)}")
        return chosen
    return read


_TOP = {
    "max_age_days": _number, "salary_min_usd_month": _number, "employment": _choices(EMPLOYMENT),
    "allowed_countries": _names, "min_fit": _number, "europe_penalty": _number, "candidate_notes": _names,
    "drop_rules": _names, "summary_language": _text,
}
_STACKS = {**{name: _switch for name in STACKS}, "go_experience": _choices(GO_EXPERIENCE)}
_POSTINGS = {"languages": _choices(LANGUAGES), "remote_only": _switch}
_REJECT = {name: _switch for name in REJECT}
_SECTIONS = {"stacks": _STACKS, "postings": _POSTINGS, "reject": _REJECT}
MOVED_KEYS = frozenset(_TOP) - {"summary_language"}  # they stood in config.toml before filters.toml appeared


def _read(table: object, readers: dict, section: str = "") -> dict:
    if not isinstance(table, dict):
        raise SettingsError(f"[{section}] must be a section")
    where = f" in [{section}]" if section else ""
    for key in table:
        if key not in readers:
            raise SettingsError(f"unknown setting {key!r}{where}; possible names: {', '.join(readers)}")
    return {key: readers[key](f"{section}.{key}" if section else key, value) for key, value in table.items()}


def parse_filters(data: dict) -> dict:
    """The fields of Filters from the parsed file; SettingsError names the first setting that is wrong.

    A setting that is left out has its default; a stack or a reject switch that is left out is off.
    """
    top = {key: value for key, value in data.items() if key not in _SECTIONS}
    fields = _read(top, _TOP)
    stacks = _read(data.get("stacks", {}), _STACKS, "stacks")
    reject = _read(data.get("reject", {}), _REJECT, "reject")
    fields.update(_read(data.get("postings", {}), _POSTINGS, "postings"))
    fields["stacks"] = tuple(name for name in STACKS if stacks.get(name))
    if not fields["stacks"]:
        raise SettingsError(f"no stack is switched on in [stacks]; possible names: {', '.join(STACKS)}")
    if "go_experience" in stacks:
        fields["go_experience"] = stacks["go_experience"]
    fields["reject"] = tuple(name for name in REJECT if reject.get(name))
    return fields


def read_filters(path: Path) -> dict:
    try:
        with Path(path).open("rb") as f:
            return parse_filters(tomllib.load(f))
    except FileNotFoundError:
        raise SettingsError(f"Filters file not found: {path} (copy filters.example.toml and edit it)") from None
    except (SettingsError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{path}: {exc}") from None
