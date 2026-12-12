"""Access to the Massive flat files (S3-compatible), behind a small interface.

`S3ObjectStore` wraps boto3; tests use an in-memory fake implementing `ObjectStore`.
boto3 errors are translated into `AccessDeniedError` / `AuthenticationError`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import SecretStr

from noam.data.ingest.errors import (
    MASSIVE_AUTH_HINT,
    MASSIVE_DENIED_HINT,
    AccessDeniedError,
    AuthenticationError,
)

if TYPE_CHECKING:
    from mypy_boto3_s3.client import S3Client

_DENIED_CODES = {"403", "AccessDenied", "Forbidden"}
_AUTH_CODES = {"401", "InvalidAccessKeyId", "SignatureDoesNotMatch", "Unauthorized"}


class ObjectStore(Protocol):
    def list_objects(self, prefix: str) -> Iterator[tuple[str, int]]:
        """(key, size) of every object under `prefix`."""
        ...

    def list_subprefixes(self, prefix: str) -> list[str]:
        """Immediate 'sub-folders' of `prefix` (e.g. years)."""
        ...

    def object_size(self, key: str) -> int:
        """Size of one object (HEAD request)."""
        ...

    def download(self, key: str, destination: Path) -> None:
        """Download one object to `destination` (overwritten if present)."""
        ...


def translate_client_error(error: Exception) -> Exception:
    """Map a botocore ClientError to a NOAM error; other exceptions are returned as is."""
    response: Any = getattr(error, "response", None)
    if not isinstance(response, dict):
        return error
    err: Any = response.get("Error", {})  # pyright: ignore[reportUnknownMemberType]
    code = str(err.get("Code", "")) if isinstance(err, dict) else ""
    status = str(response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))  # pyright: ignore[reportUnknownMemberType]
    # Credential codes first: InvalidAccessKeyId is returned with HTTP 403.
    if code in _AUTH_CODES or status == "401":
        return AuthenticationError(MASSIVE_AUTH_HINT)
    if code in _DENIED_CODES or status == "403":
        return AccessDeniedError(MASSIVE_DENIED_HINT)
    return error


class S3ObjectStore:
    """Massive flat files over S3 (boto3)."""

    def __init__(
        self, *, endpoint: str, bucket: str, access_key: SecretStr, secret_key: SecretStr
    ) -> None:
        self.bucket = bucket
        self._endpoint = endpoint
        self._access_key = access_key
        self._secret_key = secret_key
        self._client: S3Client | None = None

    def _s3(self) -> S3Client:
        if self._client is None:
            import boto3
            from botocore.config import Config

            session = boto3.Session(
                aws_access_key_id=self._access_key.get_secret_value(),
                aws_secret_access_key=self._secret_key.get_secret_value(),
            )
            self._client = session.client(
                "s3",
                endpoint_url=self._endpoint,
                config=Config(
                    signature_version="s3v4",
                    retries={"max_attempts": 10, "mode": "adaptive"},
                    max_pool_connections=32,
                    connect_timeout=30,
                    read_timeout=120,
                ),
            )
        return self._client

    def list_objects(self, prefix: str) -> Iterator[tuple[str, int]]:
        from botocore.exceptions import ClientError

        try:
            pages = (
                self._s3()
                .get_paginator("list_objects_v2")
                .paginate(Bucket=self.bucket, Prefix=prefix)
            )
            for page in pages:
                for obj in page.get("Contents", []):
                    yield obj.get("Key", ""), int(obj.get("Size", 0))
        except ClientError as e:
            raise translate_client_error(e) from None

    def list_subprefixes(self, prefix: str) -> list[str]:
        from botocore.exceptions import ClientError

        try:
            response = self._s3().list_objects_v2(Bucket=self.bucket, Prefix=prefix, Delimiter="/")
        except ClientError as e:
            raise translate_client_error(e) from None
        return [p.get("Prefix", "") for p in response.get("CommonPrefixes", [])]

    def object_size(self, key: str) -> int:
        from botocore.exceptions import ClientError

        try:
            return int(self._s3().head_object(Bucket=self.bucket, Key=key)["ContentLength"])
        except ClientError as e:
            raise translate_client_error(e) from None

    def download(self, key: str, destination: Path) -> None:
        from botocore.exceptions import ClientError

        try:
            self._s3().download_file(self.bucket, key, str(destination))
        except ClientError as e:
            raise translate_client_error(e) from None
