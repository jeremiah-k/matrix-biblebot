"""Resource ownership throughout startup, including cancellation."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from biblebot import bot
from biblebot.auth import Credentials


@pytest.mark.parametrize(
    "failure", [asyncio.CancelledError(), RuntimeError("restore failed")]
)
async def test_client_closes_when_startup_is_interrupted(monkeypatch, failure):
    client = MagicMock()
    client.close = AsyncMock()
    client.restore_login.side_effect = (
        failure if isinstance(failure, RuntimeError) else None
    )
    bot_double = MagicMock()
    bot_double.http_session = None
    bot_double.close = AsyncMock()
    bot_double.start = AsyncMock()
    monkeypatch.setattr(bot, "AsyncClient", lambda *a, **k: client)
    monkeypatch.setattr(bot, "BibleBot", lambda *a, **k: bot_double)
    monkeypatch.setattr(
        bot,
        "load_credentials",
        lambda: Credentials("https://server", "@bot:server", "token", "DEVICE"),
    )
    monkeypatch.setattr(bot, "load_environment", lambda *a: (None, {}))
    monkeypatch.setattr(
        bot,
        "perform_startup_update_check",
        AsyncMock(
            side_effect=failure if isinstance(failure, asyncio.CancelledError) else None
        ),
    )

    with pytest.raises(type(failure)):
        await bot.main(config={"matrix_room_ids": ["!room:server"]})
    bot_double.start.assert_not_awaited()
    bot_double.close.assert_awaited_once()
    client.close.assert_awaited_once()


async def test_readiness_waits_for_sync_and_keys_and_clears_on_failure(monkeypatch):
    from nio.responses import (
        KeysUploadError,
        KeysUploadResponse,
        SyncError,
        SyncResponse,
    )

    client = MagicMock()
    client.should_upload_keys = True
    instance = bot.BibleBot(
        {"matrix": {"room_ids": [], "e2ee": {"enabled": True}}}, client
    )
    notify = MagicMock()
    monkeypatch.setattr(bot, "notify_systemd", notify)
    monkeypatch.setattr(bot.asyncio, "sleep", AsyncMock())

    async def sync_forever(**kwargs):
        assert kwargs["full_state"]
        observe = client.add_response_callback.call_args.args[0]
        assert not instance.ready.is_set()
        await observe(SyncResponse.from_dict({"next_batch": "first"}))
        assert not instance.ready.is_set()
        await observe(KeysUploadError("rejected", "M_FORBIDDEN"))
        assert not instance.ready.is_set()
        assert notify.call_args.args == ("STATUS=Waiting for Matrix encryption keys",)

        await observe(KeysUploadResponse(0, 50))
        assert instance.ready.is_set()
        assert notify.call_args.args == ("READY=1\nSTATUS=Matrix connection ready",)

        await observe(SyncError("temporary failure", "M_UNKNOWN"))
        assert not instance.ready.is_set()
        await observe(SyncResponse.from_dict({"next_batch": "recovered"}))
        assert instance.ready.is_set()

    client.sync_forever = AsyncMock(side_effect=sync_forever)
    try:
        await instance.start()
    finally:
        await instance.close()
    assert not instance.ready.is_set()


@pytest.mark.parametrize("failure_kind", ["sync", "key upload"])
async def test_invalid_session_exits_sync_without_retries(monkeypatch, failure_kind):
    from nio.responses import KeysUploadError, SyncError

    client = MagicMock()
    client.should_upload_keys = False
    instance = bot.BibleBot({"matrix_room_ids": []}, client)
    notify = MagicMock()
    monkeypatch.setattr(bot, "notify_systemd", notify)

    async def sync_forever(**_kwargs):
        observe = client.add_response_callback.call_args.args[0]
        error_type = SyncError if failure_kind == "sync" else KeysUploadError
        await observe(error_type("rejected", "M_UNKNOWN_TOKEN"))

    client.sync_forever = AsyncMock(side_effect=sync_forever)
    try:
        with pytest.raises(bot.MatrixAuthenticationError, match="biblebot auth login"):
            await instance.start()
    finally:
        await instance.close()

    client.sync_forever.assert_awaited_once()
    assert not instance.ready.is_set()
    notify.assert_called_with("STATUS=Matrix session rejected")
