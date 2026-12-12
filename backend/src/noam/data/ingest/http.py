"""HTTP access (Massive REST, CBOE, SEC) behind a small interface.

`RequestsHttp` wraps a requests session with retries on 429/5xx (as the S1 kit);
tests use an in-memory fake implementing `HttpClient`. Secrets (bearer token,
SEC user agent) are only placed in request headers, never in URLs or messages.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from pydantic import SecretStr

Params = Mapping[str, str | int]
ProgressCallback = Callable[[int, int], None]  # (bytes received, bytes expected or 0)


class HttpStatusError(Exception):
    """Non-2xx HTTP response."""

    def __init__(self, status: int, url: str, detail: str = "") -> None:
        super().__init__(f"HTTP {status} sur {url}" + (f" : {detail}" if detail else ""))
        self.status = status
        self.url = url


class HttpClient(Protocol):
    def get_json(self, url: str, params: Params | None = None) -> Any:
        """GET and decode JSON; raises HttpStatusError on a non-2xx status."""
        ...

    def probe(self, url: str, params: Params | None = None) -> int:
        """HTTP status of a GET (body not downloaded)."""
        ...

    def download(
        self, url: str, destination: Path, progress: ProgressCallback | None = None
    ) -> tuple[int, int]:
        """Stream a GET to `destination`; returns (bytes received, bytes expected or 0)."""
        ...


class RequestsHttp:
    """HttpClient over requests, with retries and backoff."""

    def __init__(
        self,
        *,
        user_agent: str | SecretStr,
        bearer: SecretStr | None = None,
        attempts: int = 8,
        timeout: float = 60.0,
    ) -> None:
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

        self._timeout = timeout
        self._session = requests.Session()
        retry = Retry(
            total=attempts,
            backoff_factor=2,
            backoff_max=60,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "HEAD"),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        agent = user_agent.get_secret_value() if isinstance(user_agent, SecretStr) else user_agent
        self._session.headers["User-Agent"] = agent
        if bearer is not None:
            self._session.headers["Authorization"] = f"Bearer {bearer.get_secret_value()}"

    def get_json(self, url: str, params: Params | None = None) -> Any:
        response = self._session.get(url, params=params, timeout=self._timeout)
        if not response.ok:
            raise HttpStatusError(response.status_code, response.url.split("?")[0])
        return response.json()

    def probe(self, url: str, params: Params | None = None) -> int:
        with self._session.get(url, params=params, timeout=self._timeout, stream=True) as r:
            return r.status_code

    def download(
        self, url: str, destination: Path, progress: ProgressCallback | None = None
    ) -> tuple[int, int]:
        with self._session.get(url, stream=True, timeout=120) as response:
            if not response.ok:
                raise HttpStatusError(response.status_code, url)
            # With a compressed transfer, Content-Length does not match the decoded bytes.
            encoding = response.headers.get("Content-Encoding", "identity").lower()
            expected = (
                0 if encoding != "identity" else int(response.headers.get("Content-Length", 0))
            )
            received = 0
            with destination.open("wb") as f:
                for block in response.iter_content(chunk_size=1 << 20):
                    f.write(block)
                    received += len(block)
                    if progress is not None:
                        progress(received, expected)
        return received, expected
