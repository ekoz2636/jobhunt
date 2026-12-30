import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ATTEMPTS = 3  # first try plus two retries
RETRIED_CLIENT_ERRORS = frozenset({408, 429})  # the other 4xx answers will not change on a second try


class HttpError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # the HTTP status of an answer that is not retried (404 among them), else None


class Http:
    def __init__(self, user_agent: str, min_interval: float = 1.0, timeout: float = 30.0,
                 retry_delay: float = 2.0) -> None:
        self.user_agent = user_agent
        self.min_interval = min_interval
        self.timeout = timeout
        self.retry_delay = retry_delay
        self._next_request: dict[str, float] = {}  # host -> the earliest time of its next request
        self._lock = threading.Lock()  # sources run in parallel threads

    def get_text(self, url: str) -> str:
        return self._get(url, lambda text: text)

    def get_json(self, url: str) -> object:
        return self._get(url, json.loads)

    def _get(self, url: str, convert):
        last_error: Exception | None = None
        for attempt in range(ATTEMPTS):
            if attempt:
                time.sleep(self.retry_delay)
            try:
                return convert(self._fetch(url))
            except urllib.error.HTTPError as exc:
                exc.close()  # an error response holds its socket until closed
                if 400 <= exc.code < 500 and exc.code not in RETRIED_CLIENT_ERRORS:
                    raise HttpError(f"GET {url} failed: HTTP status {exc.code}", status=exc.code) from exc
                last_error = exc
            except (OSError, ValueError, http.client.HTTPException) as exc:  # URLError/HTTPError are OSError, JSONDecodeError is ValueError
                last_error = exc
        raise HttpError(f"GET {url} failed after {ATTEMPTS} attempts: {last_error}") from last_error

    def _fetch(self, url: str) -> str:
        self._wait_for_host(urlsplit(url).netloc)
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            if response.status != 200:
                raise OSError(f"HTTP status {response.status}")
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")

    def _wait_for_host(self, host: str) -> None:
        with self._lock:  # take a slot and sleep outside the lock, so other hosts are not held up
            now = time.monotonic()
            start = max(now, self._next_request.get(host, now))
            self._next_request[host] = start + self.min_interval
        if start > now:
            time.sleep(start - now)
