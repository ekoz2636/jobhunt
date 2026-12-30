import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from jobhunt.model import Vacancy
from jobhunt.prefilter import NO_STACK
from jobhunt.textutil import dedupe_key

MAX_ATTEMPTS = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vacancies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    salary TEXT NOT NULL DEFAULT '',
    employment TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    posted_at TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    facts TEXT NOT NULL DEFAULT '{}',
    fit INTEGER NOT NULL DEFAULT 0,
    flags TEXT NOT NULL DEFAULT '[]',
    attempts INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT '',
    exported_at TEXT NOT NULL DEFAULT '',
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_vacancies_dedupe_key ON vacancies (dedupe_key);
CREATE TABLE IF NOT EXISTS ats_probes (
    company_key TEXT NOT NULL,
    company TEXT NOT NULL,
    site TEXT NOT NULL,
    slug TEXT NOT NULL,
    result TEXT NOT NULL,      -- 'found', 'missing' or 'unknown' (no clear answer yet)
    checked_at TEXT NOT NULL,  -- YYYY-MM-DD
    failures INTEGER NOT NULL DEFAULT 0,  -- runs in a row without a clear answer
    PRIMARY KEY (company_key, site, slug)
);
"""

_VACANCY_FIELDS = (
    "source", "source_id", "url", "title", "company", "location",
    "salary", "employment", "tags", "description", "posted_at", "apply_url",
)


# SQL by stack: the posting names it or one of its main frameworks.
_NAMES = {stack: "(" + " OR ".join(f"title || ' ' || description LIKE '%{word}%'" for word in words) + ")"
          for stack, words in (("php", ("php", "laravel", "symfony", "yii")),
                               ("typescript_fullstack", ("typescript", "node.js", "nestjs")), ("go", ("golang",)))}


@dataclass
class StoredVacancy:
    id: int
    vacancy: Vacancy
    status: str
    reason: str
    facts: dict
    fit: int
    flags: list[str]
    first_seen: str
    decided_at: str


@dataclass(frozen=True)
class AtsProbe:
    """What one address of a company on a hiring site answered: 'found', 'missing' or 'unknown'."""
    company_key: str
    company: str
    site: str
    slug: str
    result: str
    checked_at: str
    failures: int = 0  # runs in a row without a clear answer


def _to_stored(row: sqlite3.Row) -> StoredVacancy:
    return StoredVacancy(
        id=row["id"],
        vacancy=Vacancy(**{f: row[f] for f in _VACANCY_FIELDS}),
        status=row["status"],
        reason=row["reason"],
        facts=json.loads(row["facts"]),
        fit=row["fit"],
        flags=json.loads(row["flags"]),
        first_seen=row["first_seen"],
        decided_at=row["decided_at"],
    )


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(vacancies)")}
        if "exported_at" not in columns:
            self._db.execute("ALTER TABLE vacancies ADD COLUMN exported_at TEXT NOT NULL DEFAULT ''")
            self._db.commit()

    def close(self) -> None:
        self._db.close()

    def is_known(self, source: str, source_id: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM vacancies WHERE source = ? AND source_id = ?", (source, source_id)
        ).fetchone()
        return row is not None

    def known_ids(self) -> set[tuple[str, str]]:
        """(source, source_id) of every stored posting."""
        return {(r["source"], r["source_id"]) for r in self._db.execute("SELECT source, source_id FROM vacancies")}

    def has_dedupe_key(self, key: str, since: str) -> bool:
        if not key:
            return False
        row = self._db.execute(
            "SELECT 1 FROM vacancies WHERE dedupe_key = ? AND first_seen >= ? AND status NOT IN ('filtered', 'error')",
            (key, since),
        ).fetchone()
        return row is not None

    def count_status(self, status: str) -> int:
        return self._db.execute("SELECT COUNT(*) FROM vacancies WHERE status = ?", (status,)).fetchone()[0]

    def add(self, v: Vacancy, status: str, reason: str, now: str) -> int | None:
        cols = (*_VACANCY_FIELDS, "dedupe_key", "status", "reason", "first_seen")
        values = (*(getattr(v, f) for f in _VACANCY_FIELDS), dedupe_key(v.company, v.title), status, reason, now)
        cur = self._db.execute(
            f"INSERT OR IGNORE INTO vacancies ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            values,
        )
        self._db.commit()
        return cur.lastrowid if cur.rowcount else None

    def ready(self) -> list[StoredVacancy]:
        """The queue for the model: PHP postings first, so the other stacks never hold them up, then the newest."""
        rows = self._db.execute(
            "SELECT * FROM vacancies WHERE status = 'ready' "
            f"ORDER BY {_NAMES["php"]} DESC, posted_at = '', posted_at DESC, id"
        ).fetchall()
        return [_to_stored(r) for r in rows]

    def judged(self) -> list[StoredVacancy]:
        """Postings with a verdict made from the model's facts, oldest first."""
        rows = self._db.execute("SELECT * FROM vacancies WHERE status IN ('accepted', 'rejected') "
                                "AND decided_at <> '' AND facts <> '{}' ORDER BY decided_at, id").fetchall()
        return [_to_stored(r) for r in rows]

    def save_verdict(
        self, vid: int, status: str, reason: str, facts: dict, fit: int, flags: list[str], now: str
    ) -> None:
        self._db.execute(
            "UPDATE vacancies SET status = ?, reason = ?, facts = ?, fit = ?, flags = ?, decided_at = ? WHERE id = ?",
            (status, reason, json.dumps(facts, ensure_ascii=False), fit, json.dumps(flags, ensure_ascii=False), now, vid),
        )
        self._db.commit()

    def mark_failed(self, vid: int) -> None:
        self._db.execute(
            "UPDATE vacancies SET attempts = attempts + 1, "
            "status = CASE WHEN attempts + 1 >= ? THEN 'error' ELSE status END WHERE id = ?",
            (MAX_ATTEMPTS, vid),
        )
        self._db.commit()

    def _listed(self, status: str, stamp: str) -> list[StoredVacancy]:
        rows = self._db.execute(
            "SELECT * FROM vacancies WHERE status = ? AND exported_at = ? ORDER BY fit DESC, id",
            (status, stamp),
        ).fetchall()
        return [_to_stored(r) for r in rows]

    def unexported(self, status: str) -> list[StoredVacancy]:
        return self._listed(status, "")

    def exported_in(self, status: str, stamp: str) -> list[StoredVacancy]:
        return self._listed(status, stamp)

    def mark_exported(self, ids: Iterable[int], stamp: str) -> None:
        with self._db:
            self._db.executemany("UPDATE vacancies SET exported_at = ? WHERE id = ?", [(stamp, i) for i in ids])

    def last_export(self) -> str:
        return self._db.execute("SELECT COALESCE(MAX(exported_at), '') FROM vacancies").fetchone()[0]

    def companies(self, stack: str) -> list[str]:
        """Companies of postings that mention the stack (and were not rejected for theirs), newest first."""
        rows = self._db.execute(
            f"SELECT company FROM vacancies WHERE company <> '' AND reason <> ? AND {_NAMES[stack]} "
            "GROUP BY company ORDER BY MAX(id) DESC", (NO_STACK,)
        ).fetchall()
        return [r["company"] for r in rows]

    def ats_probes(self) -> list[AtsProbe]:
        rows = self._db.execute(
            "SELECT company_key, company, site, slug, result, checked_at, failures FROM ats_probes ORDER BY rowid"
        ).fetchall()
        return [AtsProbe(*r) for r in rows]

    def save_ats_probe(self, p: AtsProbe) -> None:
        self._db.execute(
            "INSERT INTO ats_probes (company_key, company, site, slug, result, checked_at, failures) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (company_key, site, slug) DO UPDATE SET "
            "company = excluded.company, result = excluded.result, checked_at = excluded.checked_at, "
            "failures = excluded.failures",
            (p.company_key, p.company, p.site, p.slug, p.result, p.checked_at, p.failures),
        )
        self._db.commit()
