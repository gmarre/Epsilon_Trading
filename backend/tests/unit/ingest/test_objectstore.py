from __future__ import annotations

import pytest
from botocore.exceptions import ClientError

from noam.data.ingest.errors import AccessDeniedError, AuthenticationError
from noam.data.ingest.objectstore import translate_client_error


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "x"}, "ResponseMetadata": {"HTTPStatusCode": status}},  # pyright: ignore[reportArgumentType]
        "ListObjectsV2",
    )


@pytest.mark.parametrize(("code", "status"), [("AccessDenied", 403), ("Forbidden", 403), ("", 403)])
def test_denied_is_translated(code: str, status: int) -> None:
    error = translate_client_error(client_error(code, status))
    assert isinstance(error, AccessDeniedError)
    assert "abonnement résilié" in str(error)


@pytest.mark.parametrize(("code", "status"), [("InvalidAccessKeyId", 403), ("", 401)])
def test_bad_credentials_are_translated(code: str, status: int) -> None:
    # InvalidAccessKeyId comes with HTTP 403 but is a credentials problem.
    error = translate_client_error(client_error(code, status))
    assert isinstance(error, AuthenticationError)
    assert "clés Massive refusées" in str(error)


def test_other_errors_pass_through() -> None:
    original = client_error("SlowDown", 503)
    assert translate_client_error(original) is original
