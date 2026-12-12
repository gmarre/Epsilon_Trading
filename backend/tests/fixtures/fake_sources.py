"""In-memory fakes of the remote sources (no network)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from noam.data.ingest.errors import (
    MASSIVE_AUTH_HINT,
    MASSIVE_DENIED_HINT,
    AccessDeniedError,
    AuthenticationError,
)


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
