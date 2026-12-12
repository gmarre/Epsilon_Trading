"""Expected ingestion failures, carrying a user-facing message (French, no traceback)."""

from __future__ import annotations


class IngestError(Exception):
    """Expected failure: the CLI prints the message and exits with code 1."""


class ConfigurationError(IngestError):
    """Missing or invalid setting (keys, user agent...)."""


class AccessDeniedError(IngestError):
    """The source refused access (HTTP/S3 403): plan expired or out of scope."""


class AuthenticationError(IngestError):
    """The source rejected the credentials (HTTP 401, invalid S3 key)."""


MASSIVE_DENIED_HINT = (
    "accès refusé par Massive : abonnement résilié ou expiré, ou données hors du plan "
    "(Developer = 10 ans glissants)."
)
MASSIVE_AUTH_HINT = (
    "clés Massive refusées : vérifie MASSIVE_* dans .env (dashboard Massive > Keys)."
)
