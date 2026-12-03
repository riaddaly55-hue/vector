"""Normalized provider errors. Messages are scrubbed of secrets before they are stored."""

from __future__ import annotations

from enum import StrEnum

from vector.kernel.errors import VectorError
from vector.kernel.redaction import redact_text


class ErrorKind(StrEnum):
    AUTHENTICATION = "authentication"  # bad or missing credential
    PERMISSION = "permission"  # credential valid but not allowed (incl. billing)
    RATE_LIMITED = "rate_limited"
    OVERLOADED = "overloaded"
    INVALID_REQUEST = "invalid_request"
    NOT_FOUND = "not_found"  # e.g. unknown model
    TIMEOUT = "timeout"
    NETWORK = "network"  # connection dropped mid-request
    UNAVAILABLE = "unavailable"  # could not connect at all
    SERVER = "server"
    PROTOCOL = "protocol"  # malformed or truncated response
    CANCELLED = "cancelled"
    NOT_CONFIGURED = "not_configured"
    FORBIDDEN = "forbidden"  # refused by Guardian before any network call


MAX_MESSAGE = 500


class ProviderError(VectorError):
    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        provider: str,
        status_code: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
        code: str | None = None,
        partial_text: str | None = None,
    ) -> None:
        clean = redact_text(message)[:MAX_MESSAGE]
        super().__init__(f"[{provider}] {kind.value}: {clean}")
        self.kind = kind
        self.message = clean
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after = retry_after
        self.code = code
        self.partial_text = partial_text  # text streamed before the failure, if any

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "kind": self.kind.value,
            "message": self.message,
            "status_code": self.status_code,
            "retryable": self.retryable,
            "code": self.code,
        }


def kind_for_status(status: int) -> ErrorKind:
    if status == 401:
        return ErrorKind.AUTHENTICATION
    if status in (402, 403):
        return ErrorKind.PERMISSION
    if status == 404:
        return ErrorKind.NOT_FOUND
    if status == 408:
        return ErrorKind.TIMEOUT
    if status == 429:
        return ErrorKind.RATE_LIMITED
    if status in (503, 529):
        return ErrorKind.OVERLOADED
    if status >= 500:
        return ErrorKind.SERVER
    return ErrorKind.INVALID_REQUEST


# Only failures where the request was certainly not processed, or the provider asked us to
# come back later, are retried; a retry must never double-bill a completed generation.
RETRYABLE = frozenset(
    {ErrorKind.RATE_LIMITED, ErrorKind.OVERLOADED, ErrorKind.SERVER, ErrorKind.UNAVAILABLE}
)
