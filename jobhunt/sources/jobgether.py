"""Jobgether: its site is closed to scripts, its public Lever board is not."""
from collections.abc import Iterator

from jobhunt.model import Vacancy
from jobhunt.sources import lever
from jobhunt.sources._common import FetchContext, unique_fresh

NAME = "jobgether"
# The IT team only: about 14 MB instead of 49, and every PHP posting is in it.
URL = "https://api.lever.co/v0/postings/jobgether?mode=json&team=IT"


def fetch(ctx: FetchContext) -> Iterator[Vacancy]:
    # Jobgether lists on behalf of employers it does not name: its own name as the company would merge different
    # employers' postings in the company-and-title dedupe and lead the hiring-sites probe to its own board.
    yield from unique_fresh(lever.parse(ctx.http.get_json(URL), NAME, ""), ctx.cutoff, set())
