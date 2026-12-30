from dataclasses import dataclass


@dataclass
class Vacancy:
    source: str
    source_id: str
    url: str
    title: str
    company: str = ""
    location: str = ""
    salary: str = ""
    employment: str = ""
    tags: str = ""
    description: str = ""  # plain text
    posted_at: str = ""  # YYYY-MM-DD or ""
    apply_url: str = ""
