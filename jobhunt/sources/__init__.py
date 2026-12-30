from collections.abc import Callable, Iterator

from jobhunt.model import Vacancy
from jobhunt.sources import (arbeitnow, ats, djinni, getmatch, getonbrd, habr, himalayas, hn, hnjobs, jobgether,
                             jobicy, landingjobs, larajobs, remotefirstjobs, remoteok, remotive, rss,
                             telegram, workable, workingnomads, wpjobs)
from jobhunt.sources._common import FetchContext

SOURCES: dict[str, Callable[[FetchContext], Iterator[Vacancy]]] = {
    **{module.NAME: module.fetch for module in (himalayas, hn, larajobs, jobicy, workingnomads, remoteok, remotive,
                                                 workable, getonbrd, jobgether, arbeitnow, landingjobs,
                                                 getmatch, remotefirstjobs, djinni, wpjobs, telegram, habr,
                                                 hnjobs, ats)},
    rss.WWR_NAME: rss.fetch_wwr,
    rss.JOBSPRESSO_NAME: rss.fetch_jobspresso,
}

# Sources that start from what the other ones have brought in: they run after those are stored.
AFTER_OTHERS: frozenset[str] = frozenset({ats.NAME})

# Boards that list only remote jobs: a role there is remote unless its text says otherwise.
REMOTE_ONLY: frozenset[str] = frozenset(
    {module.NAME for module in (himalayas, jobicy, workingnomads, remoteok, remotive, workable, jobgether,
                                remotefirstjobs)}
    | {rss.WWR_NAME, rss.JOBSPRESSO_NAME}
)

__all__ = ["AFTER_OTHERS", "REMOTE_ONLY", "SOURCES", "FetchContext"]
