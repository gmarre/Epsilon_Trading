"""In-memory fakes of the remote sources (no network)."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from noam.data.ingest.errors import (
    MASSIVE_AUTH_HINT,
    MASSIVE_DENIED_HINT,
    AccessDeniedError,
    AuthenticationError,
)
from noam.data.ingest.http import HttpStatusError


class FakeObjectStore:
    """ObjectStore backed by a dict {key: bytes}."""

    def __init__(
        self,
        objects: dict[str, bytes],
        *,
        denied: set[str] | None = None,
        deny_all: bool = False,
        reject_credentials: bool = False,
        fail_times: dict[str, int] | None = None,
        wrong_size: set[str] | None = None,
    ) -> None:
        self.objects = objects
        self.denied = denied or set()
        self.deny_all = deny_all
        self.reject_credentials = reject_credentials
        self.fail_times = dict(fail_times or {})
        self.wrong_size = wrong_size or set()
        self.downloads: list[str] = []
        self.list_calls = 0

    def _guard(self, key: str = "") -> None:
        if self.reject_credentials:
            raise AuthenticationError(MASSIVE_AUTH_HINT)
        if self.deny_all or key in self.denied:
            raise AccessDeniedError(MASSIVE_DENIED_HINT)

    def list_objects(self, prefix: str) -> Iterator[tuple[str, int]]:
        self._guard()
        self.list_calls += 1
        for key in sorted(self.objects):
            if key.startswith(prefix):
                yield key, len(self.objects[key])

    def list_subprefixes(self, prefix: str) -> list[str]:
        self._guard()
        subs = {
            prefix + k[len(prefix) :].split("/", 1)[0] + "/"
            for k in self.objects
            if k.startswith(prefix)
        }
        return sorted(subs)

    def object_size(self, key: str) -> int:
        self._guard(key)
        return len(self.objects[key])

    def download(self, key: str, destination: Path) -> None:
        self._guard(key)
        if self.fail_times.get(key, 0) > 0:
            self.fail_times[key] -= 1
            raise ConnectionError("transient network error")
        self.downloads.append(key)
        payload = self.objects[key]
        if key in self.wrong_size:
            payload = payload[:-1]
        destination.write_bytes(payload)


class FakeHttp:
    """HttpClient fake: JSON handler, downloadable files and probe statuses by URL."""

    def __init__(
        self,
        *,
        json_handler: Callable[[str, Mapping[str, str | int] | None], Any] | None = None,
        files: dict[str, bytes] | None = None,
        statuses: dict[str, int] | None = None,
        expected_sizes: dict[str, int] | None = None,
    ) -> None:
        self.json_handler = json_handler
        self.files = files or {}
        self.statuses = statuses or {}
        self.expected_sizes = expected_sizes or {}
        self.json_calls: list[tuple[str, dict[str, str | int] | None]] = []
        self.downloads: list[str] = []

    def get_json(self, url: str, params: Mapping[str, str | int] | None = None) -> Any:
        self.json_calls.append((url, dict(params) if params is not None else None))
        status = self.statuses.get(url, 200)
        if status >= 400:
            raise HttpStatusError(status, url)
        assert self.json_handler is not None
        return self.json_handler(url, params)

    def probe(self, url: str, params: Mapping[str, str | int] | None = None) -> int:
        return self.statuses.get(url, 200)

    def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
    ) -> tuple[int, int]:
        status = self.statuses.get(url, 200)
        if status >= 400:
            raise HttpStatusError(status, url)
        self.downloads.append(url)
        payload = self.files[url]
        destination.write_bytes(payload)
        if progress is not None:
            progress(len(payload), self.expected_sizes.get(url, len(payload)))
        return len(payload), self.expected_sizes.get(url, len(payload))
