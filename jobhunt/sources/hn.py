from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources._common import FetchContext, job_list, text, unique_fresh
from jobhunt.textutil import html_to_text, iso_date

NAME = "hn"
QUERIES = ("php", "laravel", "symfony", "typescript", "golang")
THREADS_URL = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=6"
COMMENTS_URL = "https://hn.algolia.com/api/v1/search?tags=comment,story_{id}&query={q}&hitsPerPage=100"
ITEM_URL = "https://news.ycombinator.com/item?id={id}"
THREAD_TITLE = "Ask HN: Who is hiring?"
MAX_THREADS = 2
TITLE_LIMIT = 120


def parse_threads(payload: object) -> list[str]:
    """objectIDs of the first two "Who is hiring?" threads."""
    ids = [text(hit.get("objectID")) for hit in job_list(payload, "hits")
           if text(hit.get("title")).startswith(THREAD_TITLE)]
    return [i for i in ids if i][:MAX_THREADS]


def parse_comments(payload: object) -> list[Vacancy]:
    """Top-level comments (direct replies to the thread story) as vacancies."""
    result = []
    for hit in job_list(payload, "hits"):
        parent, story = text(hit.get("parent_id")), text(hit.get("story_id"))
        body = html_to_text(text(hit.get("comment_text")))
        object_id = text(hit.get("objectID"))
        if not (object_id and body and parent and parent == story):
            continue
        first_line = body.split("\n", 1)[0]
        result.append(Vacancy(
            source=NAME,
            source_id=object_id,
            url=ITEM_URL.format(id=object_id),
            title=first_line[:TITLE_LIMIT],
            company=first_line.split("|", 1)[0].strip() if "|" in first_line else "",
            description=body,
            posted_at=iso_date(hit.get("created_at")),
        ))
    return result


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    seen: set[str] = set()
    for thread in parse_threads(ctx.http.get_json(THREADS_URL)):
        for q in QUERIES:
            payload = ctx.http.get_json(COMMENTS_URL.format(id=thread, q=q))
            yield from unique_fresh(parse_comments(payload), ctx.cutoff, seen)
