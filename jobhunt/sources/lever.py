"""Postings of one Lever board (api.lever.co/v0/postings/<slug>?mode=json)."""
from jobhunt.model import Vacancy
from jobhunt.sources._common import job_list, join, label, text
from jobhunt.textutil import html_to_text, iso_date


def _description(job: dict) -> str:
    parts = [text(job.get("descriptionPlain"))]
    for item in job.get("lists") if isinstance(job.get("lists"), list) else []:
        if isinstance(item, dict):
            parts += [label(item.get("text")), html_to_text(text(item.get("content")))]
    parts.append(text(job.get("additionalPlain")))
    return "\n".join(p for p in parts if p)


def _posted(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return iso_date(value / 1000)  # milliseconds


def parse(payload: object, source: str, company: str) -> list[Vacancy]:
    result = []
    for job in job_list(payload, None):
        categories = job.get("categories") if isinstance(job.get("categories"), dict) else {}
        place = label(join(categories.get("allLocations"))) or label(categories.get("location"))
        result.append(Vacancy(
            source=source,
            source_id=text(job.get("id")),
            url=text(job.get("hostedUrl")),
            title=label(job.get("text")),
            company=company,
            location=" · ".join(p for p in (place, label(job.get("workplaceType"))) if p),
            employment=label(categories.get("commitment")),
            tags=label(categories.get("team")),
            description=_description(job),
            posted_at=_posted(job.get("createdAt")),
            apply_url=text(job.get("applyUrl")),
        ))
    return result
