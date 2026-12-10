"""Tests for pure message-retry policy and final-chunk body composition."""

from __future__ import annotations

import html as _html
from unittest.mock import MagicMock

import pytest

from biblebot.constants.messages import (
    ERROR_SEND_FORBIDDEN,
    ERROR_SEND_OTHER,
    ERROR_SEND_RATE_LIMITED,
    MESSAGE_SUFFIX,
)
from biblebot.messaging import (
    classify_send_failure,
    compose_final_chunk_bodies,
    is_error_response,
    is_rate_limit_response,
    response_retry_delay_seconds,
    send_failure_notice,
)


def _fake_error_response(status_code=None, retry_after_ms=None):
    from nio.responses import ErrorResponse

    return ErrorResponse(
        message="boom", status_code=status_code, retry_after_ms=retry_after_ms
    )


def test_is_error_response_detects_nio_error_response():
    from nio.responses import ErrorResponse

    assert is_error_response(ErrorResponse("limit exceeded", "M_LIMIT_EXCEEDED"))
    assert not is_error_response(MagicMock(spec=[]))
    assert not is_error_response(None)


def test_is_rate_limit_response_matches_errcode_and_status():
    assert is_rate_limit_response(_fake_error_response("M_LIMIT_EXCEEDED"))
    assert is_rate_limit_response(_fake_error_response(429))
    assert not is_rate_limit_response(_fake_error_response("M_UNKNOWN"))
    assert not is_rate_limit_response(None)


def test_is_rate_limit_response_checks_errcode_field_separately():
    """A M_LIMIT_EXCEEDED errcode is retriable even with a non-429 status."""
    resp = _fake_error_response(status_code=503)
    resp.errcode = "M_LIMIT_EXCEEDED"
    assert is_rate_limit_response(resp)


def test_response_retry_delay_uses_server_hint_with_jitter():
    delay = response_retry_delay_seconds(
        _fake_error_response(retry_after_ms=2000), attempt=0, rng=lambda lo, hi: 1.0
    )
    assert delay == pytest.approx(2.0)


def test_response_retry_delay_falls_back_and_grows_with_attempts():
    def rng(lo, hi):
        return 1.0

    first = response_retry_delay_seconds(_fake_error_response(), attempt=0, rng=rng)
    second = response_retry_delay_seconds(_fake_error_response(), attempt=2, rng=rng)
    assert first > 0
    assert second > first


def test_compose_final_chunk_bodies_with_reference():
    plain, rendered = compose_final_chunk_bodies(
        "For God so loved the world",
        "For God so loved the world",
        reference="John 3:16",
    )

    assert plain == f"For God so loved the world - John 3:16{MESSAGE_SUFFIX}"
    assert rendered == (
        f"For God so loved the world - John 3:16{_html.escape(MESSAGE_SUFFIX)}"
    )


def test_compose_final_chunk_bodies_without_reference():
    plain, rendered = compose_final_chunk_bodies(
        "For God so loved the world",
        "For God so loved the world",
        reference=None,
    )

    assert plain == f"For God so loved the world{MESSAGE_SUFFIX}"
    assert rendered == f"For God so loved the world{_html.escape(MESSAGE_SUFFIX)}"


def test_classify_send_failure_kinds():
    assert (
        classify_send_failure(_fake_error_response(status_code="M_LIMIT_EXCEEDED"))
        == "rate_limited"
    )
    assert classify_send_failure(_fake_error_response(status_code="M_FORBIDDEN")) == (
        "forbidden"
    )
    assert classify_send_failure(_fake_error_response(403)) == "forbidden"
    assert classify_send_failure(_fake_error_response("M_UNKNOWN")) == "other"
    assert classify_send_failure(None) == "other"


def test_classify_send_failure_checks_both_markers_independently():
    """An unknown errcode must not mask a forbidden HTTP status (and vice versa)."""
    mixed = _fake_error_response(status_code=403)
    mixed.errcode = "M_UNKNOWN"
    assert classify_send_failure(mixed) == "forbidden"

    mixed_reverse = _fake_error_response(status_code=200)
    mixed_reverse.errcode = "M_FORBIDDEN"
    assert classify_send_failure(mixed_reverse) == "forbidden"

    neither = _fake_error_response(200)
    neither.errcode = "M_UNKNOWN"
    assert classify_send_failure(neither) == "other"


def test_send_failure_notice_maps_classification_to_message():
    assert send_failure_notice("rate_limited") == ERROR_SEND_RATE_LIMITED
    assert send_failure_notice("forbidden") == ERROR_SEND_FORBIDDEN
    assert send_failure_notice("other") == ERROR_SEND_OTHER


@pytest.mark.parametrize("hint", ["bad", -1, 0, float("nan"), float("inf"), None])
def test_invalid_retry_hint_uses_positive_default(hint):
    delay = response_retry_delay_seconds(
        _fake_error_response(retry_after_ms=hint), attempt=0, rng=lambda *_: 1
    )
    assert delay == 1.0


def test_rate_limit_can_come_from_http_status_without_matrix_error_code():
    response = _fake_error_response()
    response.transport_response = MagicMock(status=429)
    assert is_rate_limit_response(response)


def test_retry_jitter_never_sends_before_the_server_hint():
    delay = response_retry_delay_seconds(
        _fake_error_response(retry_after_ms=2000), attempt=0, rng=lambda low, high: low
    )
    assert delay == 2


def test_http_retry_after_honors_longer_delay_than_legacy_matrix_hint():
    response = _fake_error_response(retry_after_ms=2_000)
    response.transport_response = MagicMock(headers={"Retry-After": "45"})
    assert response_retry_delay_seconds(response, attempt=0, rng=lambda *args: 1) == 45


def test_http_retry_after_accepts_http_dates(monkeypatch):
    response = _fake_error_response()
    response.transport_response = MagicMock(
        headers={"Retry-After": "Thu, 01 Jan 1970 00:01:00 GMT"}
    )
    monkeypatch.setattr("biblebot.messaging.time.time", lambda: 0)
    assert response_retry_delay_seconds(response, attempt=0, rng=lambda *args: 1) == 60
