from dataclasses import replace
from pathlib import Path

from jobhunt.config import Config, load
from jobhunt.filters import REJECT
from jobhunt.http import HttpError
from jobhunt.sources._common import PHRASE_QUERIES, QUERIES

ROOT = Path(__file__).resolve().parent.parent
ALL_QUERIES = tuple(q for queries in QUERIES.values() for q in queries)
ALL_PHRASES = tuple(q for queries in PHRASE_QUERIES.values() for q in queries)


def example_config(**changes) -> Config:
    """The settings of the example files with every reject switch on."""
    cfg = load(ROOT / "config.example.toml", ROOT / "filters.example.toml")
    return replace(cfg, **{"reject": REJECT, **changes})


class FakeHttp:
    """Test double for jobhunt.http.Http: serves canned responses by exact URL."""

    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def _get(self, url: str) -> object:
        self.calls.append(url)
        if url not in self.responses:
            raise HttpError(f"no canned response for {url}")
        answer = self.responses[url]
        if isinstance(answer, BaseException):  # a canned failure
            raise answer
        return answer

    def get_json(self, url: str) -> object:
        return self._get(url)

    def get_text(self, url: str) -> str:
        return self._get(url)  # type: ignore[return-value]
