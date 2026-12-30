from jobhunt.http import HttpError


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
