import unittest
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import discord

from analytics import JST, AnalyticsTracker
from config import Config
from main import RGAAssistant

ACTIVITY_GUILD_ID = 1
OTHER_GUILD_ID = 2
ANNOUNCE_CHANNEL_ID = 200
EVENT_CHANNEL_ID = 250
NORMAL_CHANNEL_ID = 300
EXCLUDED_CHANNEL_ID = 50
POSTED_AT = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)


def make_config(**overrides) -> Config:
    settings = dict(
        discord_token="token",
        ticket_category_ids=(10,),
        excluded_channel_ids=(),
        cancel_trigger="image",
        reminder_trigger_texts=(),
        reminder_after=timedelta(days=14),
        reminder_targets=("ticket",),
        retention_days=90,
        operations_channel_id=555,
        application_notify_channels=(),
        operations_mention_role_id=None,
        operations_mention_user_id=None,
        retry_base_seconds=60.0,
        retry_max_seconds=21600.0,
        retry_max_attempts=6,
        database_url="postgresql://localhost/rga",
        lecture_role_ids=(),
        lecture_reminder_minutes=15,
        lecture_announce_channel_id=None,
        application_status_mode="simple",
        jev_api_key=None,
        jev_model="typesafe/jev-1.14",
        jev_confidence_threshold=0.7,
        jev_history_limit=50,
        jev_evaluation_cooldown_seconds=600.0,
        todo_base_url=None,
        todo_list_token=None,
        todo_webhook_secret=None,
        todo_webhook_port=None,
        todo_role_ids=(),
        todo_excluded_user_ids=(),
        todo_decide_channels=(),
        todo_remind_channel_id=None,
        todo_remind_time=time(19, 0),
        gemini_api_key=None,
        gemini_model="gemini-2.5-flash",
        meeting_log_role_ids=(),
        meeting_log_auto_source_channels=(),
        meeting_log_auto_post_channel_id=None,
        meeting_log_interval=timedelta(hours=72),
        meeting_log_window=timedelta(hours=72),
        analytics_database_url="postgresql://example.invalid/analytics",
        activity_guild_id=ACTIVITY_GUILD_ID,
        announce_channel_ids=(ANNOUNCE_CHANNEL_ID,),
        event_channel_ids=(),
        english_channel_ids=(),
        activity_role_ids=(),
        activity_excluded_channel_ids=(EXCLUDED_CHANNEL_ID,),
    )
    settings.update(overrides)
    return Config(**settings)


class FakeAnalyticsDatabase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []

    def _record(self, name: str, args: tuple, kwargs: dict) -> None:
        self.calls.append((name, args, kwargs))

    async def upsert_user(
        self,
        user_id: int,
        display_name: str,
        avatar_url: str | None = None,
    ) -> None:
        self._record(
            "upsert_user",
            (user_id, display_name),
            {"avatar_url": avatar_url},
        )

    async def update_user_display_name(
        self,
        user_id: int,
        display_name: str,
        avatar_url: str | None = None,
    ) -> None:
        self._record(
            "update_user_display_name",
            (user_id, display_name),
            {"avatar_url": avatar_url},
        )

    async def record_message(self, **kwargs) -> None:
        self._record("record_message", (), kwargs)

    async def record_announcement(self, **kwargs) -> None:
        self._record("record_announcement", (), kwargs)

    async def add_reaction(self, **kwargs) -> None:
        self._record("add_reaction", (), kwargs)

    async def remove_reaction(self, **kwargs) -> None:
        self._record("remove_reaction", (), kwargs)

    async def replace_announcement_reactions(
        self, message_id: int, reactions
    ) -> None:
        self._record(
            "replace_announcement_reactions",
            (message_id, list(reactions)),
            {},
        )

    async def mark_announcement_deleted(self, message_id: int) -> None:
        self._record("mark_announcement_deleted", (message_id,), {})

    def names(self) -> list[str]:
        return [name for name, _args, _kwargs in self.calls]

    def calls_named(self, name: str) -> list[tuple[tuple, dict]]:
        return [
            (args, kwargs)
            for call_name, args, kwargs in self.calls
            if call_name == name
        ]


class FailingAnalyticsDatabase:
    async def upsert_user(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def update_user_display_name(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def record_message(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def record_announcement(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def add_reaction(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def remove_reaction(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def replace_announcement_reactions(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")

    async def mark_announcement_deleted(self, *args, **kwargs) -> None:
        raise RuntimeError("analytics database unavailable")


class FakeAvatar:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def with_size(self, size: int) -> SimpleNamespace:
        return SimpleNamespace(url=f"{self.base_url}?size={size}")


def make_author(
    user_id: int = 1001,
    display_name: str = "Alice",
    bot: bool = False,
    avatar_url: str | None = None,
):
    return SimpleNamespace(
        id=user_id,
        display_name=display_name,
        bot=bot,
        display_avatar=None if avatar_url is None else FakeAvatar(avatar_url),
    )


def make_channel(
    channel_id: int = NORMAL_CHANNEL_ID,
    parent_id: int | None = None,
    name: str | None = None,
    parent=None,
):
    return SimpleNamespace(
        id=channel_id,
        parent_id=parent_id,
        name=name,
        parent=parent,
    )


def make_message(
    *,
    message_id: int = 9001,
    guild_id: int | None = ACTIVITY_GUILD_ID,
    channel_id: int = NORMAL_CHANNEL_ID,
    parent_id: int | None = None,
    channel_name: str | None = None,
    channel_parent=None,
    author=None,
    webhook_id: int | None = None,
    message_type: discord.MessageType = discord.MessageType.default,
    content: str = "こんにちは",
    created_at: datetime = POSTED_AT,
    reactions: list | None = None,
):
    return SimpleNamespace(
        id=message_id,
        guild=None if guild_id is None else SimpleNamespace(id=guild_id),
        channel=make_channel(
            channel_id, parent_id, name=channel_name, parent=channel_parent
        ),
        author=author or make_author(),
        webhook_id=webhook_id,
        type=message_type,
        content=content,
        created_at=created_at,
        reactions=list(reactions or []),
    )


def make_reaction_payload(
    *,
    guild_id: int | None = ACTIVITY_GUILD_ID,
    channel_id: int = ANNOUNCE_CHANNEL_ID,
    message_id: int = 9001,
    user_id: int = 1001,
    emoji=None,
    member=None,
):
    payload = SimpleNamespace(
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
        user_id=user_id,
        emoji=emoji or discord.PartialEmoji(name="👍"),
        member=member,
    )
    return payload


def make_message_delete_payload(
    *,
    guild_id: int | None = ACTIVITY_GUILD_ID,
    channel_id: int = ANNOUNCE_CHANNEL_ID,
    message_id: int = 9001,
):
    return SimpleNamespace(
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
    )


def make_member(
    *,
    user_id: int = 1001,
    display_name: str = "Alice",
    bot: bool = False,
    guild_id: int = ACTIVITY_GUILD_ID,
    avatar_url: str | None = None,
):
    return SimpleNamespace(
        id=user_id,
        display_name=display_name,
        bot=bot,
        guild=SimpleNamespace(id=guild_id),
        display_avatar=None if avatar_url is None else FakeAvatar(avatar_url),
    )


class FakeReaction:
    def __init__(self, emoji, users: list) -> None:
        self.emoji = emoji
        self._users = users

    def users(self):
        async def iterate():
            for user in self._users:
                yield user

        return iterate()


class FakeHistoryChannel:
    def __init__(self, channel_id: int, messages: list) -> None:
        self.id = channel_id
        self._messages = messages
        self.history_calls: list[dict] = []

    def history(self, *, limit=None, after=None):
        self.history_calls.append({"limit": limit, "after": after})

        async def iterate():
            for message in self._messages:
                yield message

        return iterate()


class FakeGuild:
    def __init__(self, guild_id: int, channel=None, channels=None) -> None:
        self.id = guild_id
        self._channels: dict[int, object] = {}
        if channel is not None:
            self._channels[channel.id] = channel
        for item in channels or ():
            self._channels[item.id] = item

    def get_channel(self, channel_id: int):
        return self._channels.get(channel_id)


class FakeEventTracker:
    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    async def process_message(self, message) -> None:
        self.events.append(("message", message))

    async def record_reaction_add(self, payload) -> None:
        self.events.append(("reaction_add", payload))

    async def record_reaction_remove(self, payload) -> None:
        self.events.append(("reaction_remove", payload))

    async def record_message_delete(self, payload) -> None:
        self.events.append(("message_delete", payload))

    async def record_member_update(self, before, after) -> None:
        self.events.append(("member_update", (before, after)))


class AnalyticsTrackerMessageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.database = FakeAnalyticsDatabase()
        self.tracker = AnalyticsTracker(self.config, self.database)

    async def test_process_message_records_human_message_and_user(self) -> None:
        message = make_message()
        await self.tracker.process_message(message)
        self.assertEqual(
            self.database.names(), ["record_message", "upsert_user"]
        )
        _args, kwargs = self.database.calls_named("record_message")[0]
        self.assertEqual(
            kwargs,
            {
                "message_id": 9001,
                "guild_id": ACTIVITY_GUILD_ID,
                "channel_id": NORMAL_CHANNEL_ID,
                "user_id": 1001,
                "posted_at": POSTED_AT,
            },
        )
        self.assertEqual(
            self.database.calls_named("upsert_user"),
            [((1001, "Alice"), {"avatar_url": None})],
        )

    async def test_process_message_records_user_avatar_url(self) -> None:
        message = make_message(
            author=make_author(
                avatar_url="https://cdn.discordapp.com/avatars/1001/abc"
            )
        )
        await self.tracker.process_message(message)
        self.assertEqual(
            self.database.calls_named("upsert_user"),
            [
                (
                    (1001, "Alice"),
                    {
                        "avatar_url": (
                            "https://cdn.discordapp.com/avatars/1001/abc"
                            "?size=128"
                        )
                    },
                )
            ],
        )

    async def test_process_message_ignores_bot_and_webhook_activity(self) -> None:
        bot_message = make_message(author=make_author(bot=True))
        await self.tracker.process_message(bot_message)
        self.assertEqual(self.database.calls, [])

        webhook_message = make_message(
            author=make_author(bot=False), webhook_id=777
        )
        await self.tracker.process_message(webhook_message)
        self.assertEqual(self.database.calls, [])

    async def test_process_message_records_bot_announcement_without_activity(
        self,
    ) -> None:
        message = make_message(
            channel_id=ANNOUNCE_CHANNEL_ID,
            author=make_author(user_id=2001, display_name="告知Bot", bot=True),
            content="告知タイトル\n詳細はこちら",
        )
        await self.tracker.process_message(message)
        self.assertEqual(
            self.database.names(), ["record_announcement"]
        )
        _args, kwargs = self.database.calls_named("record_announcement")[0]
        self.assertEqual(
            kwargs,
            {
                "message_id": 9001,
                "channel_id": ANNOUNCE_CHANNEL_ID,
                "author_id": 2001,
                "author_name": "告知Bot",
                "posted_at": POSTED_AT,
                "excerpt": "告知タイトル",
                "kind": "announcement",
                "language": "ja",
            },
        )

    async def test_process_message_records_human_announcement_both_ways(
        self,
    ) -> None:
        message = make_message(
            channel_id=ANNOUNCE_CHANNEL_ID,
            content="あ" * 200,
        )
        await self.tracker.process_message(message)
        self.assertEqual(
            self.database.names(),
            ["record_message", "upsert_user", "record_announcement"],
        )
        _args, kwargs = self.database.calls_named("record_announcement")[0]
        self.assertEqual(kwargs["author_name"], "Alice")
        self.assertEqual(len(kwargs["excerpt"]), 120)
        self.assertTrue(kwargs["excerpt"].endswith("…"))

    async def test_process_message_thread_under_announce_channel_is_activity(
        self,
    ) -> None:
        message = make_message(
            channel_id=201, parent_id=ANNOUNCE_CHANNEL_ID
        )
        await self.tracker.process_message(message)
        self.assertEqual(
            self.database.names(), ["record_message", "upsert_user"]
        )
        _args, kwargs = self.database.calls_named("record_message")[0]
        self.assertEqual(kwargs["channel_id"], 201)
        self.assertEqual(self.database.calls_named("record_announcement"), [])

    async def test_process_message_ignores_excluded_channel_and_its_thread(
        self,
    ) -> None:
        await self.tracker.process_message(
            make_message(channel_id=EXCLUDED_CHANNEL_ID)
        )
        await self.tracker.process_message(
            make_message(channel_id=999, parent_id=EXCLUDED_CHANNEL_ID)
        )
        self.assertEqual(self.database.calls, [])

    async def test_process_message_ignores_ticket_and_closed_channels(
        self,
    ) -> None:
        await self.tracker.process_message(
            make_message(channel_id=700, channel_name="ticket-0042")
        )
        await self.tracker.process_message(
            make_message(channel_id=701, channel_name="closed-0004")
        )
        await self.tracker.process_message(
            make_message(
                channel_id=702,
                parent_id=700,
                channel_name="相談スレッド",
                channel_parent=SimpleNamespace(name="ticket-0042"),
            )
        )
        self.assertEqual(self.database.calls, [])

    async def test_process_message_skips_before_analytics_start(self) -> None:
        await self.tracker.process_message(
            make_message(
                message_id=9101,
                created_at=datetime(2026, 8, 11, 23, 59, tzinfo=JST),
            )
        )
        await self.tracker.process_message(
            make_message(
                message_id=9102,
                channel_id=ANNOUNCE_CHANNEL_ID,
                created_at=datetime(2026, 8, 11, 23, 59, tzinfo=JST),
            )
        )
        self.assertEqual(self.database.calls, [])

        await self.tracker.process_message(
            make_message(
                message_id=9103,
                created_at=datetime(2026, 8, 12, 0, 0, tzinfo=JST),
            )
        )
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in self.database.calls_named(
                    "record_message"
                )
            ],
            [9103],
        )

    async def test_process_message_excluded_announce_channel_records_only_announcement(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(
                activity_excluded_channel_ids=(ANNOUNCE_CHANNEL_ID,)
            ),
            self.database,
        )
        message = make_message(
            channel_id=ANNOUNCE_CHANNEL_ID,
            content="告知タイトル\n詳細はこちら",
        )
        await tracker.process_message(message)
        self.assertEqual(self.database.names(), ["record_announcement"])
        _args, kwargs = self.database.calls_named("record_announcement")[0]
        self.assertEqual(kwargs["message_id"], 9001)
        self.assertEqual(kwargs["excerpt"], "告知タイトル")

    async def test_process_message_excluded_announce_channel_thread_is_skipped(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(
                activity_excluded_channel_ids=(ANNOUNCE_CHANNEL_ID,)
            ),
            self.database,
        )
        await tracker.process_message(
            make_message(channel_id=201, parent_id=ANNOUNCE_CHANNEL_ID)
        )
        self.assertEqual(self.database.calls, [])

    async def test_process_message_ignores_other_guild_and_dm(self) -> None:
        await self.tracker.process_message(make_message(guild_id=OTHER_GUILD_ID))
        await self.tracker.process_message(make_message(guild_id=None))
        self.assertEqual(self.database.calls, [])

    async def test_process_message_ignores_system_message_types(self) -> None:
        await self.tracker.process_message(
            make_message(message_type=discord.MessageType.pins_add)
        )
        await self.tracker.process_message(
            make_message(
                channel_id=ANNOUNCE_CHANNEL_ID,
                message_type=discord.MessageType.pins_add,
            )
        )
        self.assertEqual(self.database.calls, [])

    async def test_process_message_without_announce_channel_records_activity_only(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(announce_channel_ids=()), self.database
        )
        await tracker.process_message(
            make_message(channel_id=ANNOUNCE_CHANNEL_ID)
        )
        self.assertEqual(
            self.database.names(), ["record_message", "upsert_user"]
        )

    async def test_process_message_records_event_channel_with_event_kind(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(event_channel_ids=(EVENT_CHANNEL_ID,)), self.database
        )
        message = make_message(
            channel_id=EVENT_CHANNEL_ID,
            author=make_author(user_id=2002, display_name="イベントBot", bot=True),
            content="イベント告知タイトル\n詳細",
        )
        await tracker.process_message(message)
        self.assertEqual(self.database.names(), ["record_announcement"])
        _args, kwargs = self.database.calls_named("record_announcement")[0]
        self.assertEqual(kwargs["kind"], "event")
        self.assertEqual(kwargs["language"], "ja")
        self.assertEqual(kwargs["channel_id"], EVENT_CHANNEL_ID)
        self.assertEqual(kwargs["excerpt"], "イベント告知タイトル")

    async def test_process_message_records_english_announcement_language(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(english_channel_ids=(ANNOUNCE_CHANNEL_ID,)),
            self.database,
        )
        message = make_message(
            channel_id=ANNOUNCE_CHANNEL_ID,
            author=make_author(user_id=2003, display_name="InfoBot", bot=True),
            content="English announcement",
        )
        await tracker.process_message(message)
        _args, kwargs = self.database.calls_named("record_announcement")[0]
        self.assertEqual(kwargs["kind"], "announcement")
        self.assertEqual(kwargs["language"], "en")


class AnalyticsTrackerReactionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.database = FakeAnalyticsDatabase()
        self.tracker = AnalyticsTracker(self.config, self.database)

    async def test_record_reaction_add_ignores_bot_and_records_human(
        self,
    ) -> None:
        bot_payload = make_reaction_payload(
            member=SimpleNamespace(bot=True, display_name="Bot")
        )
        await self.tracker.record_reaction_add(bot_payload)
        self.assertEqual(self.database.calls, [])

        human_payload = make_reaction_payload(
            member=SimpleNamespace(bot=False, display_name="Alice")
        )
        await self.tracker.record_reaction_add(human_payload)
        self.assertEqual(self.database.names(), ["add_reaction"])
        _args, kwargs = self.database.calls_named("add_reaction")[0]
        self.assertEqual(
            kwargs,
            {
                "message_id": 9001,
                "user_id": 1001,
                "emoji": "👍",
                "display_name": "Alice",
            },
        )

    async def test_record_reaction_add_uses_custom_emoji_key(self) -> None:
        payload = make_reaction_payload(
            emoji=discord.PartialEmoji(name="party", id=12345),
            member=SimpleNamespace(bot=False, display_name="Alice"),
        )
        await self.tracker.record_reaction_add(payload)
        _args, kwargs = self.database.calls_named("add_reaction")[0]
        self.assertEqual(kwargs["emoji"], "party:12345")

    async def test_record_reaction_add_tracks_event_channel(self) -> None:
        tracker = AnalyticsTracker(
            make_config(event_channel_ids=(EVENT_CHANNEL_ID,)), self.database
        )
        await tracker.record_reaction_add(
            make_reaction_payload(
                channel_id=EVENT_CHANNEL_ID,
                member=SimpleNamespace(bot=False, display_name="Alice"),
            )
        )
        self.assertEqual(self.database.names(), ["add_reaction"])
        _args, kwargs = self.database.calls_named("add_reaction")[0]
        self.assertEqual(kwargs["message_id"], 9001)

    async def test_record_reaction_add_ignores_other_channel_guild_and_dm(
        self,
    ) -> None:
        human_member = SimpleNamespace(bot=False, display_name="Alice")
        for payload in (
            make_reaction_payload(
                channel_id=NORMAL_CHANNEL_ID, member=human_member
            ),
            make_reaction_payload(
                channel_id=201, member=human_member
            ),  # thread under announce channel
            make_reaction_payload(guild_id=OTHER_GUILD_ID, member=human_member),
            make_reaction_payload(guild_id=None, member=human_member),
        ):
            await self.tracker.record_reaction_add(payload)
        self.assertEqual(self.database.calls, [])

    async def test_record_reaction_remove_calls_remove_reaction(self) -> None:
        payload = make_reaction_payload(
            emoji=discord.PartialEmoji(name="party", id=12345),
            member=None,
        )
        await self.tracker.record_reaction_remove(payload)
        self.assertEqual(self.database.names(), ["remove_reaction"])
        _args, kwargs = self.database.calls_named("remove_reaction")[0]
        self.assertEqual(
            kwargs,
            {
                "message_id": 9001,
                "user_id": 1001,
                "emoji": "party:12345",
            },
        )

    async def test_record_reaction_remove_ignores_bot_and_other_channel(
        self,
    ) -> None:
        await self.tracker.record_reaction_remove(
            make_reaction_payload(
                member=SimpleNamespace(bot=True, display_name="Bot")
            )
        )
        await self.tracker.record_reaction_remove(
            make_reaction_payload(channel_id=NORMAL_CHANNEL_ID)
        )
        self.assertEqual(self.database.calls, [])

    async def test_excluded_announce_channel_events_are_still_recorded(
        self,
    ) -> None:
        database = FakeAnalyticsDatabase()
        tracker = AnalyticsTracker(
            make_config(
                activity_excluded_channel_ids=(ANNOUNCE_CHANNEL_ID,)
            ),
            database,
        )
        human = SimpleNamespace(bot=False, display_name="Alice")
        await tracker.record_reaction_add(
            make_reaction_payload(channel_id=201, member=human)
        )
        await tracker.record_reaction_add(
            make_reaction_payload(member=human)
        )
        await tracker.record_reaction_remove(
            make_reaction_payload(member=human)
        )
        await tracker.record_message_delete(make_message_delete_payload())
        self.assertEqual(
            database.names(),
            [
                "add_reaction",
                "remove_reaction",
                "mark_announcement_deleted",
            ],
        )


class AnalyticsTrackerOtherEventTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.database = FakeAnalyticsDatabase()
        self.tracker = AnalyticsTracker(self.config, self.database)

    async def test_record_message_delete_marks_only_announcement_channel(
        self,
    ) -> None:
        await self.tracker.record_message_delete(make_message_delete_payload())
        self.assertEqual(
            self.database.calls_named("mark_announcement_deleted"),
            [((9001,), {})],
        )

        self.database.calls.clear()
        for payload in (
            make_message_delete_payload(channel_id=NORMAL_CHANNEL_ID),
            make_message_delete_payload(guild_id=OTHER_GUILD_ID),
            make_message_delete_payload(guild_id=None),
        ):
            await self.tracker.record_message_delete(payload)
        self.assertEqual(self.database.calls, [])

    async def test_record_member_update_updates_only_on_display_name_change(
        self,
    ) -> None:
        before = make_member(display_name="Alice")
        same = make_member(display_name="Alice")
        await self.tracker.record_member_update(before, same)
        self.assertEqual(self.database.calls, [])

        changed = make_member(display_name="Alice2")
        await self.tracker.record_member_update(before, changed)
        self.assertEqual(
            self.database.calls_named("update_user_display_name"),
            [((1001, "Alice2"), {"avatar_url": None})],
        )

        self.database.calls.clear()
        await self.tracker.record_member_update(
            make_member(display_name="Alice", guild_id=OTHER_GUILD_ID),
            make_member(display_name="Alice2", guild_id=OTHER_GUILD_ID),
        )
        await self.tracker.record_member_update(
            make_member(display_name="Bot1", bot=True),
            make_member(display_name="Bot2", bot=True),
        )
        self.assertEqual(self.database.calls, [])

    async def test_record_member_update_updates_when_only_avatar_changes(
        self,
    ) -> None:
        before = make_member(
            avatar_url="https://cdn.discordapp.com/avatars/1001/old"
        )
        after = make_member(
            avatar_url="https://cdn.discordapp.com/avatars/1001/new"
        )
        await self.tracker.record_member_update(before, after)
        self.assertEqual(
            self.database.calls_named("update_user_display_name"),
            [
                (
                    (1001, "Alice"),
                    {
                        "avatar_url": (
                            "https://cdn.discordapp.com/avatars/1001/new"
                            "?size=128"
                        )
                    },
                )
            ],
        )

    async def test_record_member_update_ignores_dm(self) -> None:
        before = make_member()
        del before.guild
        after = make_member(display_name="Alice2")
        del after.guild
        await self.tracker.record_member_update(before, after)
        self.assertEqual(self.database.calls, [])


class AnalyticsTrackerSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.database = FakeAnalyticsDatabase()
        self.tracker = AnalyticsTracker(self.config, self.database)

    async def test_sync_announcement_reactions_excludes_bots(self) -> None:
        message = SimpleNamespace(
            id=9001,
            reactions=[
                FakeReaction(
                    "👍",
                    [
                        make_author(user_id=1, display_name="Alice"),
                        make_author(user_id=2, display_name="Bot", bot=True),
                    ],
                ),
                FakeReaction(
                    discord.PartialEmoji(name="party", id=55),
                    [make_author(user_id=3, display_name="Bob")],
                ),
            ],
        )
        await self.tracker.sync_announcement_reactions(message)
        self.assertEqual(
            self.database.calls_named("replace_announcement_reactions"),
            [
                (
                    (
                        9001,
                        [
                            (1, "👍", "Alice"),
                            (3, "party:55", "Bob"),
                        ],
                    ),
                    {},
                )
            ],
        )

    async def test_sync_announcement_reactions_replaces_with_empty_list(
        self,
    ) -> None:
        message = SimpleNamespace(id=9001, reactions=[])
        await self.tracker.sync_announcement_reactions(message)
        self.assertEqual(
            self.database.calls_named("replace_announcement_reactions"),
            [((9001, []), {})],
        )

    async def test_sync_recent_announcements_processes_only_messages_since(
        self,
    ) -> None:
        since = POSTED_AT
        old_message = make_message(
            message_id=8001,
            channel_id=ANNOUNCE_CHANNEL_ID,
            created_at=since - timedelta(seconds=1),
            author=make_author(user_id=9, display_name="OldBot", bot=True),
            reactions=[
                FakeReaction(
                    "👍", [make_author(user_id=8, display_name="OldHuman")]
                )
            ],
        )
        new_message = make_message(
            message_id=8002,
            channel_id=ANNOUNCE_CHANNEL_ID,
            created_at=since + timedelta(minutes=1),
            author=make_author(user_id=10, display_name="NewBot", bot=True),
            content="新しい告知",
            reactions=[
                FakeReaction(
                    "🎉",
                    [
                        make_author(user_id=11, display_name="Human"),
                        make_author(
                            user_id=12, display_name="Bot", bot=True
                        ),
                    ],
                )
            ],
        )
        system_message = make_message(
            message_id=8003,
            channel_id=ANNOUNCE_CHANNEL_ID,
            created_at=since + timedelta(minutes=2),
            message_type=discord.MessageType.pins_add,
        )
        channel = FakeHistoryChannel(
            ANNOUNCE_CHANNEL_ID,
            [old_message, new_message, system_message],
        )
        guild = FakeGuild(ACTIVITY_GUILD_ID, channel)

        await self.tracker.sync_recent_announcements(guild, since)

        self.assertEqual(len(channel.history_calls), 1)
        self.assertEqual(channel.history_calls[0]["after"], since)
        self.assertEqual(
            self.database.names(),
            ["record_announcement", "replace_announcement_reactions"],
        )
        _args, announcement_kwargs = self.database.calls_named(
            "record_announcement"
        )[0]
        self.assertEqual(announcement_kwargs["message_id"], 8002)
        self.assertEqual(announcement_kwargs["excerpt"], "新しい告知")
        self.assertEqual(announcement_kwargs["kind"], "announcement")
        self.assertEqual(announcement_kwargs["language"], "ja")
        self.assertEqual(
            self.database.calls_named("replace_announcement_reactions"),
            [((8002, [(11, "🎉", "Human")]), {})],
        )

    async def test_sync_recent_announcements_syncs_all_kinds_and_languages(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(
                event_channel_ids=(EVENT_CHANNEL_ID,),
                english_channel_ids=(ANNOUNCE_CHANNEL_ID, EVENT_CHANNEL_ID),
            ),
            self.database,
        )
        ja_event = make_message(
            message_id=8101,
            channel_id=EVENT_CHANNEL_ID,
            created_at=POSTED_AT,
            author=make_author(user_id=21, display_name="EventBot", bot=True),
            content="日本語イベント",
        )
        en_event = make_message(
            message_id=8102,
            channel_id=EVENT_CHANNEL_ID,
            created_at=POSTED_AT + timedelta(seconds=1),
            author=make_author(user_id=22, display_name="EventBot", bot=True),
            content="English event",
        )
        en_announce = make_message(
            message_id=8103,
            channel_id=ANNOUNCE_CHANNEL_ID,
            created_at=POSTED_AT + timedelta(seconds=2),
            author=make_author(user_id=23, display_name="Bot", bot=True),
            content="English announcement",
        )
        ja_channel = FakeHistoryChannel(EVENT_CHANNEL_ID, [ja_event])
        en_channel = FakeHistoryChannel(ANNOUNCE_CHANNEL_ID, [en_announce])
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, channels=[ja_channel, en_channel]
        )

        await tracker.sync_recent_announcements(guild, POSTED_AT)

        recorded = [
            kwargs
            for _args, kwargs in self.database.calls_named(
                "record_announcement"
            )
        ]
        by_message = {item["message_id"]: item for item in recorded}
        self.assertEqual(
            set(by_message), {8101, 8103}
        )
        self.assertEqual(by_message[8101]["kind"], "event")
        self.assertEqual(by_message[8101]["language"], "en")
        self.assertEqual(by_message[8103]["kind"], "announcement")
        self.assertEqual(by_message[8103]["language"], "en")

    async def test_sync_recent_announcements_skips_missing_channel(self) -> None:
        guild = FakeGuild(ACTIVITY_GUILD_ID, channel=None)
        await self.tracker.sync_recent_announcements(guild, POSTED_AT)
        self.assertEqual(self.database.calls, [])

    async def test_sync_recent_announcements_ignores_other_guild(self) -> None:
        channel = FakeHistoryChannel(ANNOUNCE_CHANNEL_ID, [])
        guild = FakeGuild(OTHER_GUILD_ID, channel)
        await self.tracker.sync_recent_announcements(guild, POSTED_AT)
        self.assertEqual(channel.history_calls, [])
        self.assertEqual(self.database.calls, [])

    async def test_sync_recent_announcements_runs_when_channel_is_excluded(
        self,
    ) -> None:
        tracker = AnalyticsTracker(
            make_config(
                activity_excluded_channel_ids=(ANNOUNCE_CHANNEL_ID,)
            ),
            self.database,
        )
        message = make_message(
            message_id=8010,
            channel_id=ANNOUNCE_CHANNEL_ID,
            created_at=POSTED_AT,
            author=make_author(user_id=10, display_name="Bot", bot=True),
            content="告知",
            reactions=[
                FakeReaction(
                    "👍",
                    [make_author(user_id=11, display_name="Human")],
                )
            ],
        )
        channel = FakeHistoryChannel(ANNOUNCE_CHANNEL_ID, [message])
        guild = FakeGuild(ACTIVITY_GUILD_ID, channel)
        await tracker.sync_recent_announcements(guild, POSTED_AT)
        self.assertEqual(len(channel.history_calls), 1)
        self.assertEqual(
            self.database.names(),
            ["record_announcement", "replace_announcement_reactions"],
        )


class AnalyticsTrackerErrorBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_raise_on_error_reraises_database_errors(self) -> None:
        tracker = AnalyticsTracker(
            make_config(), FailingAnalyticsDatabase()
        )
        with self.assertRaises(RuntimeError):
            await tracker.process_message(
                make_message(channel_id=ANNOUNCE_CHANNEL_ID),
                raise_on_error=True,
            )
        with self.assertRaises(RuntimeError):
            await tracker.sync_announcement_reactions(
                SimpleNamespace(id=9001, reactions=[]),
                raise_on_error=True,
            )

    async def test_public_methods_log_and_swallow_database_errors(self) -> None:
        config = make_config()
        tracker = AnalyticsTracker(config, FailingAnalyticsDatabase())
        message = make_message(channel_id=ANNOUNCE_CHANNEL_ID)
        payload = make_reaction_payload(
            member=SimpleNamespace(bot=False, display_name="Alice")
        )
        channel = FakeHistoryChannel(
            ANNOUNCE_CHANNEL_ID,
            [
                make_message(
                    message_id=8002,
                    channel_id=ANNOUNCE_CHANNEL_ID,
                    author=make_author(user_id=10, display_name="Bot", bot=True),
                )
            ],
        )
        guild = FakeGuild(ACTIVITY_GUILD_ID, channel)

        with self.assertLogs("rga_assistant.analytics", level="ERROR") as logs:
            await tracker.process_message(message)
            await tracker.record_reaction_add(payload)
            await tracker.record_reaction_remove(payload)
            await tracker.record_message_delete(make_message_delete_payload())
            await tracker.record_member_update(
                make_member(display_name="Alice"),
                make_member(display_name="Alice2"),
            )
            await tracker.sync_announcement_reactions(
                SimpleNamespace(id=9001, reactions=[])
            )
            await tracker.sync_recent_announcements(guild, POSTED_AT)

        self.assertGreaterEqual(len(logs.records), 7)


class RGAAssistantAnalyticsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.client = RGAAssistant(make_config())
        self.tracker = FakeEventTracker()
        self.client.analytics_tracker = self.tracker

    async def test_on_message_calls_tracker_before_early_return(self) -> None:
        bot_message = make_message(
            guild_id=None, author=make_author(bot=True)
        )
        await self.client.on_message(bot_message)
        self.assertEqual(self.tracker.events, [("message", bot_message)])

    async def test_on_message_logs_tracker_error_and_continues(self) -> None:
        class RaisingTracker:
            async def process_message(self, message) -> None:
                raise RuntimeError("tracker failure")

        self.client.analytics_tracker = RaisingTracker()
        bot_message = make_message(
            guild_id=None, author=make_author(bot=True)
        )
        with self.assertLogs("rga_assistant", level="ERROR"):
            await self.client.on_message(bot_message)

    async def test_raw_event_handlers_forward_to_tracker(self) -> None:
        add_payload = make_reaction_payload()
        remove_payload = make_reaction_payload(user_id=1002)
        delete_payload = make_message_delete_payload()
        before = make_member(display_name="Alice")
        after = make_member(display_name="Alice2")

        await self.client.on_raw_reaction_add(add_payload)
        await self.client.on_raw_reaction_remove(remove_payload)
        await self.client.on_raw_message_delete(delete_payload)
        await self.client.on_member_update(before, after)

        self.assertEqual(
            self.tracker.events,
            [
                ("reaction_add", add_payload),
                ("reaction_remove", remove_payload),
                ("message_delete", delete_payload),
                ("member_update", (before, after)),
            ],
        )

    async def test_event_handlers_without_tracker_are_noops(self) -> None:
        self.client.analytics_tracker = None
        await self.client.on_raw_reaction_add(make_reaction_payload())
        await self.client.on_raw_reaction_remove(make_reaction_payload())
        await self.client.on_raw_message_delete(make_message_delete_payload())
        await self.client.on_member_update(
            make_member(display_name="Alice"),
            make_member(display_name="Alice2"),
        )

    async def test_event_handlers_log_tracker_errors(self) -> None:
        class RaisingTracker:
            async def record_reaction_add(self, payload) -> None:
                raise RuntimeError("boom")

            async def record_reaction_remove(self, payload) -> None:
                raise RuntimeError("boom")

            async def record_message_delete(self, payload) -> None:
                raise RuntimeError("boom")

            async def record_member_update(self, before, after) -> None:
                raise RuntimeError("boom")

        self.client.analytics_tracker = RaisingTracker()
        with self.assertLogs("rga_assistant", level="ERROR"):
            await self.client.on_raw_reaction_add(make_reaction_payload())
            await self.client.on_raw_reaction_remove(make_reaction_payload())
            await self.client.on_raw_message_delete(make_message_delete_payload())
            await self.client.on_member_update(
                make_member(display_name="Alice"),
                make_member(display_name="Alice2"),
            )

    async def test_on_message_runs_existing_handling_before_analytics(
        self,
    ) -> None:
        events: list[str] = []

        class OrderTrackingClient(RGAAssistant):
            async def _update_application_status(self, message) -> None:
                events.append("existing")

        class FakeTextChannel:
            id = NORMAL_CHANNEL_ID
            category_id = 999

        class RecordingTracker:
            async def process_message(self, message) -> None:
                events.append("analytics")

        client = OrderTrackingClient(make_config())
        client.analytics_tracker = RecordingTracker()
        message = SimpleNamespace(
            id=9100,
            author=make_author(),
            webhook_id=None,
            guild=SimpleNamespace(id=ACTIVITY_GUILD_ID),
            channel=FakeTextChannel(),
            attachments=[],
            content="",
        )
        with mock.patch("main.discord.TextChannel", FakeTextChannel):
            await client.on_message(message)
        self.assertEqual(events, ["existing", "analytics"])


class FakePool:
    def __init__(self, *, close_error: Exception | None = None) -> None:
        self.closed = False
        self.close_error = close_error

    async def close(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


class FakeSetupDatabase:
    def __init__(self, *args, **kwargs) -> None:
        self.initialized = False

    async def initialize(self) -> None:
        self.initialized = True


class RGAAssistantSetupHookAnalyticsTests(unittest.IsolatedAsyncioTestCase):
    async def run_setup_hook(
        self,
        client: RGAAssistant,
        *,
        analytics_database_factory,
        analytics_pool: FakePool | None = None,
        open_pool_analytics_error: Exception | None = None,
    ) -> SimpleNamespace:
        main_pool = FakePool()
        opened_urls: list[str] = []

        async def fake_open_pool(url: str):
            opened_urls.append(url)
            if url == client.config.analytics_database_url:
                if open_pool_analytics_error is not None:
                    raise open_pool_analytics_error
                assert analytics_pool is not None
                return analytics_pool
            return main_pool

        main_db = FakeSetupDatabase()
        lecture_db = FakeSetupDatabase()
        scheduler_started: list[bool] = []

        class FakeLectureScheduler:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def start(self) -> None:
                scheduler_started.append(True)

        with mock.patch(
            "main.open_pool", new=fake_open_pool
        ), mock.patch(
            "main.ReminderDatabase", return_value=main_db
        ), mock.patch(
            "main.LectureDatabase", return_value=lecture_db
        ), mock.patch(
            "main.LectureScheduler", FakeLectureScheduler
        ), mock.patch(
            "main.AnalyticsDatabase", new=analytics_database_factory
        ), mock.patch(
            "discord.ext.tasks.Loop.start", return_value=None
        ), mock.patch.object(
            client.tree, "sync", new=mock.AsyncMock(return_value=[])
        ) as sync_mock:
            await client.setup_hook()
        return SimpleNamespace(
            main_pool=main_pool,
            main_db=main_db,
            lecture_db=lecture_db,
            scheduler_started=scheduler_started,
            sync_mock=sync_mock,
            opened_urls=opened_urls,
        )

    async def test_setup_hook_continues_when_analytics_pool_open_fails(
        self,
    ) -> None:
        secret_url = (
            "postgresql://analytics_user:supersecret@example.invalid/analytics"
        )
        client = RGAAssistant(
            make_config(analytics_database_url=secret_url)
        )

        def must_not_create(_pool):
            raise AssertionError("analytics database must not be created")

        with self.assertLogs("rga_assistant", level="ERROR") as logs:
            result = await self.run_setup_hook(
                client,
                analytics_database_factory=must_not_create,
                open_pool_analytics_error=RuntimeError(
                    f"could not connect to {secret_url}"
                ),
            )

        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)
        self.assertIsNone(client.analytics_pool)
        self.assertIsNone(client.analytics_database)
        self.assertIsNone(client.analytics_tracker)
        self.assertIsNone(client.tree.get_command("activity"))
        self.assertIs(client.pool, result.main_pool)
        self.assertTrue(result.main_db.initialized)
        self.assertTrue(result.lecture_db.initialized)
        self.assertTrue(result.scheduler_started)
        self.assertEqual(result.sync_mock.await_count, 1)

    async def test_setup_hook_continues_when_analytics_initialize_fails(
        self,
    ) -> None:
        secret_url = (
            "postgresql://analytics_user:supersecret@example.invalid/analytics"
        )
        client = RGAAssistant(
            make_config(analytics_database_url=secret_url)
        )
        analytics_pool = FakePool(
            close_error=RuntimeError(f"close failed for {secret_url}")
        )

        class FailingAnalyticsDatabase:
            async def initialize(self) -> None:
                raise RuntimeError(f"schema failed on {secret_url}")

        with self.assertLogs("rga_assistant", level="ERROR") as logs:
            result = await self.run_setup_hook(
                client,
                analytics_database_factory=lambda _pool: FailingAnalyticsDatabase(),
                analytics_pool=analytics_pool,
            )

        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)
        self.assertTrue(analytics_pool.closed)
        self.assertIsNone(client.analytics_pool)
        self.assertIsNone(client.analytics_database)
        self.assertIsNone(client.analytics_tracker)
        self.assertIsNone(client.tree.get_command("activity"))
        self.assertTrue(result.main_db.initialized)
        self.assertTrue(result.scheduler_started)
        self.assertEqual(result.sync_mock.await_count, 1)

    async def test_setup_hook_enables_analytics_when_initialization_succeeds(
        self,
    ) -> None:
        client = RGAAssistant(make_config())
        analytics_pool = FakePool()

        class FakeAnalyticsDatabase:
            def __init__(self) -> None:
                self.initialized = False

            async def initialize(self) -> None:
                self.initialized = True

        fake_database = FakeAnalyticsDatabase()
        result = await self.run_setup_hook(
            client,
            analytics_database_factory=lambda _pool: fake_database,
            analytics_pool=analytics_pool,
        )

        self.assertTrue(fake_database.initialized)
        self.assertIs(client.analytics_pool, analytics_pool)
        self.assertIs(client.analytics_database, fake_database)
        self.assertIsNotNone(client.analytics_tracker)
        self.assertIsNotNone(client.tree.get_command("activity"))
        self.assertTrue(result.scheduler_started)


if __name__ == "__main__":
    unittest.main()
