"""Pure helpers for Matrix message-send error handling and final-chunk bodies."""

from __future__ import annotations

import html
import math
import random
import time
from email.utils import parsedate_to_datetime
from typing import Final, Literal

from biblebot.constants.matrix import DEFAULT_RETRY_AFTER_MS
from biblebot.constants.messages import (
    ERROR_SEND_FORBIDDEN,
    ERROR_SEND_OTHER,
    ERROR_SEND_RATE_LIMITED,
    MESSAGE_SUFFIX,
)

_RATE_LIMIT_STATUS: Final[int] = 429
_RATE_LIMIT_ERRCODE: Final[str] = "M_LIMIT_EXCEEDED"
SendFailureKind = Literal["rate_limited", "forbidden", "other"]


def _has_message_attr(obj: object) -> bool:
    """Return True when *obj* looks like an nio Response (has ``message``)."""
    return hasattr(obj, "message")


def is_error_response(response: object) -> bool:
    """Return True when a client return value is an nio ``ErrorResponse``.

    ``nio.AsyncClient`` methods return ``ErrorResponse`` objects instead of
    raising for Matrix-level failures, so callers must inspect return values
    rather than catch exceptions.
    """
    from nio.responses import ErrorResponse  # deferred: keeps import cost local

    return isinstance(response, ErrorResponse)


def is_rate_limit_response(response: object) -> bool:
    """Return True when an ErrorResponse is a retriable rate-limit (429).

    Mirrors nio's own detection in ``AsyncClient._send``: the limit may be
    signalled by an integer 429 status or the ``M_LIMIT_EXCEEDED`` error
    code, on either the ``status_code`` or ``errcode`` attribute depending
    on how the response was constructed.
    """
    if response is None or not _has_message_attr(response):
        return False
    markers = (
        getattr(response, "status_code", None),
        getattr(response, "errcode", None),
        getattr(getattr(response, "transport_response", None), "status", None),
    )
    return _RATE_LIMIT_STATUS in markers or _RATE_LIMIT_ERRCODE in markers


def _positive_delay(value: object) -> float:
    try:
        numeric = float(value) if isinstance(value, (str, int, float)) else 0.0
    except (ValueError, OverflowError):
        return 0.0
    return numeric if math.isfinite(numeric) and numeric > 0 else 0.0


def _retry_after_header_seconds(response: object) -> float:
    transport = getattr(response, "transport_response", None)
    headers = getattr(transport, "headers", {})
    header = headers.get("Retry-After")
    delay = _positive_delay(header)
    if delay or not header:
        return delay
    try:
        return max(0.0, parsedate_to_datetime(header).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError, OSError):
        return 0.0


def response_retry_delay_seconds(
    response: object,
    *,
    attempt: int,
    rng=random.uniform,
) -> float:
    """Compute bounded-jitter backoff for one retry of a rate-limited send.

    Uses a valid server hint as the minimum. Positive jitter spreads clients'
    retries without sending them before that minimum.
    """
    if attempt < 0:
        raise ValueError("Retry attempt must be non-negative")
    base_delay = (
        max(
            _positive_delay(getattr(response, "retry_after_ms", None)) / 1000,
            _retry_after_header_seconds(response),
        )
        or DEFAULT_RETRY_AFTER_MS / 1000
    )
    base_delay *= 2**attempt
    return base_delay * rng(1.0, 1.2)


def compose_final_chunk_bodies(
    formatted_text: str,
    html_text: str,
    *,
    reference: str | None,
) -> tuple[str, str]:
    """Compose the plain and HTML bodies for the final message chunk."""
    if reference:
        plain = f"{formatted_text} - {reference}{MESSAGE_SUFFIX}"
        rendered = (
            f"{html_text} - {html.escape(reference)}{html.escape(MESSAGE_SUFFIX)}"
        )
    else:
        plain = f"{formatted_text}{MESSAGE_SUFFIX}"
        rendered = f"{html_text}{html.escape(MESSAGE_SUFFIX)}"
    return plain, rendered


def classify_send_failure(response: object) -> SendFailureKind:
    """Return a short operator-friendly reason for a failed Matrix send.

    Maps nio ``ErrorResponse`` markers from ``errcode`` and ``status_code`` to
    ``"rate_limited"``, ``"forbidden"``, or ``"other"``. Unknown markers
    fall back to ``"other"`` so callers never have to handle an unmapped kind.
    """
    errcode = getattr(response, "errcode", None)
    status_code = getattr(response, "status_code", None)
    if is_rate_limit_response(response):
        return "rate_limited"
    if errcode == "M_FORBIDDEN" or status_code == "M_FORBIDDEN" or status_code == 403:
        return "forbidden"
    return "other"


def send_failure_notice(kind: SendFailureKind) -> str:
    """Return the user-facing notice for a classified Matrix send failure."""
    if kind == "rate_limited":
        return ERROR_SEND_RATE_LIMITED
    if kind == "forbidden":
        return ERROR_SEND_FORBIDDEN
    return ERROR_SEND_OTHER
