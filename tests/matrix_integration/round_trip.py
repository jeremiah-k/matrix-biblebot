"""Exercise the installed bot and real nio clients on a disposable Synapse."""

from __future__ import annotations

import asyncio
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

import aiohttp
from nio import (
    AsyncClient,
    AsyncClientConfig,
    KeysUploadResponse,
    MatrixRoom,
    RegisterResponse,
    RoomCreateResponse,
    RoomMessageText,
    RoomSendResponse,
    SyncResponse,
)

from biblebot import bot
from biblebot.auth import Credentials, save_credentials
from biblebot.paths import get_e2ee_store_dir

CONFIG = {
    "matrix": {"room_ids": ["#scripture:biblebot.test"], "e2ee": {"enabled": True}},
    "logging": {"log_to_file": False, "color_enabled": False},
}


async def wait_for_homeserver(transport, homeserver):
    async with asyncio.timeout(45):
        while True:
            try:
                async with transport.get(
                    f"{homeserver}/_matrix/client/versions"
                ) as response:
                    if response.ok:
                        return
            except aiohttp.ClientConnectionError:
                pass
            await asyncio.sleep(0.25)


@asynccontextmanager
async def matrix_client(*args, **kwargs):
    client = AsyncClient(*args, **kwargs)
    try:
        yield client
    finally:
        await client.close()


async def register(client, name):
    response = await client.register(name, secrets.token_urlsafe(24))
    assert isinstance(response, RegisterResponse), (
        f"Registration failed for {name}: {response}"
    )
    return response


@asynccontextmanager
async def running_bot():
    instance_created = asyncio.Queue()
    original_bot = bot.BibleBot

    def remember_instance(*args, **kwargs):
        instance = original_bot(*args, **kwargs)
        instance_created.put_nowait(instance)
        return instance

    async def local_passage(passage, *args, **kwargs):
        return "A deterministic passage for the Matrix integration test.", passage

    with (
        patch.object(bot, "BibleBot", remember_instance),
        patch.object(bot, "get_bible_text", local_passage),
        patch.object(bot, "perform_startup_update_check", AsyncMock()),
    ):
        async with asyncio.TaskGroup() as group:
            task = group.create_task(bot.main(config=CONFIG))
            try:
                async with asyncio.timeout(30):
                    instance = await instance_created.get()
                    await instance.ready.wait()
                yield instance
            finally:
                task.cancel()


async def assert_encrypted(transport, homeserver, sender, room_id, event_id):
    room = quote(room_id, safe="")
    event = quote(event_id, safe="")
    async with transport.get(
        f"{homeserver}/_matrix/client/v3/rooms/{room}/event/{event}",
        headers={"Authorization": f"Bearer {sender.access_token}"},
    ) as response:
        response.raise_for_status()
        payload = await response.json()
    assert payload["type"] == "m.room.encrypted"


async def exchange(transport, homeserver, sender, room_id, replies, passage, bot_user):
    async with asyncio.timeout(25):
        while bot_user not in sender.rooms[room_id].users:
            await asyncio.sleep(0.05)

        sent = await sender.room_send(
            room_id,
            "m.room.message",
            {"msgtype": "m.text", "body": passage},
            ignore_unverified_devices=True,
        )
        assert isinstance(sent, RoomSendResponse), (
            f"Could not send passage request: {sent}"
        )
        room, reply = await replies.get()

    assert room.room_id == room_id
    assert reply.sender == bot_user
    assert passage in reply.body
    assert "A deterministic passage" in reply.body
    await assert_encrypted(transport, homeserver, sender, room_id, sent.event_id)
    await assert_encrypted(transport, homeserver, sender, room_id, reply.event_id)


async def round_trip(homeserver: str):
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=5)
    ) as transport:
        await wait_for_homeserver(transport, homeserver)
        async with matrix_client(
            homeserver,
            config=AsyncClientConfig(encryption_enabled=False, max_limit_exceeded=0),
        ) as registration_client:
            account = await register(registration_client, "biblebot")
            save_credentials(
                Credentials(
                    homeserver, account.user_id, account.access_token, account.device_id
                )
            )

        sender_store = Path("sender-store")
        sender_store.mkdir()
        async with matrix_client(
            homeserver,
            store_path=str(sender_store.absolute()),
            config=AsyncClientConfig(
                encryption_enabled=True,
                store_sync_tokens=True,
                max_limit_exceeded=0,
                max_timeouts=0,
            ),
        ) as sender:
            await register(sender, "reader")
            upload = await sender.keys_upload()
            assert isinstance(upload, KeysUploadResponse), (
                f"Sender key upload failed: {upload}"
            )

            created = await sender.room_create(
                alias="scripture",
                room_version="12",
                federate=False,
                invite=[account.user_id],
                initial_state=[
                    {
                        "type": "m.room.encryption",
                        "state_key": "",
                        "content": {"algorithm": "m.megolm.v1.aes-sha2"},
                    }
                ],
            )
            assert isinstance(created, RoomCreateResponse), (
                f"Room creation failed: {created}"
            )
            assert ":" not in created.room_id

            synced = await sender.sync(full_state=True)
            assert isinstance(synced, SyncResponse), f"Sender sync failed: {synced}"
            assert sender.rooms[created.room_id].encrypted
            replies = asyncio.Queue()

            def collect_reply(room: MatrixRoom, event: RoomMessageText):
                if room.room_id == created.room_id and event.sender == account.user_id:
                    replies.put_nowait((room, event))

            sender.add_event_callback(collect_reply, RoomMessageText)
            async with asyncio.TaskGroup() as group:
                read_events = group.create_task(sender.sync_forever(timeout=500))
                try:
                    async with running_bot() as initial:
                        assert initial.config["matrix"]["room_ids"] == [created.room_id]
                        assert initial.client.device_id == account.device_id
                        identity_keys = initial.client.olm.account.identity_keys
                        assert any(get_e2ee_store_dir().iterdir())
                        await exchange(
                            transport,
                            homeserver,
                            sender,
                            created.room_id,
                            replies,
                            "John 3:16",
                            account.user_id,
                        )

                    async with running_bot() as restarted:
                        assert restarted.client.device_id == account.device_id
                        assert (
                            restarted.client.olm.account.identity_keys == identity_keys
                        )
                        await exchange(
                            transport,
                            homeserver,
                            sender,
                            created.room_id,
                            replies,
                            "Psalms 23:1",
                            account.user_id,
                        )
                finally:
                    read_events.cancel()

        async with transport.post(
            f"{homeserver}/_matrix/client/v3/logout",
            headers={"Authorization": f"Bearer {account.access_token}"},
        ) as response:
            response.raise_for_status()
        with patch.object(bot, "perform_startup_update_check", AsyncMock()):
            try:
                async with asyncio.timeout(10):
                    await bot.main(config=CONFIG)
            except bot.MatrixAuthenticationError:
                pass
            else:
                raise AssertionError("A revoked session must fail startup")


if __name__ == "__main__":
    asyncio.run(round_trip(sys.argv[1]))
    print(
        "Encrypted delivery, store reuse after restart, and revoked session handling passed."
    )
