import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import discord

from config import Config
from tools.backfill_activity import create_client, main, run_backfill

ACTIVITY_GUILD_ID = 1
ANNOUNCE_CHANNEL_ID = 200
EVENT_CHANNEL_ID = 250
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
        activity_excluded_channel_ids=(),
    )
    settings.update(overrides)
    return Config(**settings)


def make_forbidden() -> discord.Forbidden:
    response = SimpleNamespace(status=403, reason="Forbidden")
    return discord.Forbidden(response, "missing access")


def make_author(
    user_id: int = 1001,
    display_name: str = "Alice",
    bot: bool = False,
):
    return SimpleNamespace(id=user_id, display_name=display_name, bot=bot)


class FakeReaction:
    def __init__(self, emoji, users: list) -> None:
        self.emoji = emoji
        self._users = users

    def users(self):
        async def iterate():
            for user in self._users:
                yield user

        return iterate()


class FakeAnalyticsDatabase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self.initialized = False

    async def initialize(self) -> None:
        self.initialized = True

    def _record(self, name: str, args: tuple = (), kwargs=None) -> None:
        self.calls.append((name, args, kwargs or {}))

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

    async def record_message(self, **kwargs) -> None:
        self._record("record_message", (), kwargs)

    async def record_announcement(self, **kwargs) -> None:
        self._record("record_announcement", (), kwargs)

    async def replace_announcement_reactions(
        self, message_id: int, reactions
    ) -> None:
        self._record(
            "replace_announcement_reactions",
            (message_id, list(reactions)),
        )

    def names(self) -> list[str]:
        return [name for name, _args, _kwargs in self.calls]

    def calls_named(self, name: str) -> list[tuple[tuple, dict]]:
        return [
            (args, kwargs)
            for call_name, args, kwargs in self.calls
            if call_name == name
        ]


class FailingWriteDatabase(FakeAnalyticsDatabase):
    def __init__(
        self,
        *,
        fail_message_ids: tuple[int, ...] = (),
        fail_reaction_message_ids: tuple[int, ...] = (),
    ) -> None:
        super().__init__()
        self.fail_message_ids = set(fail_message_ids)
        self.fail_reaction_message_ids = set(fail_reaction_message_ids)

    async def record_message(self, **kwargs) -> None:
        if kwargs["message_id"] in self.fail_message_ids:
            raise RuntimeError(
                "write failed for "
                "postgresql://analytics_user:supersecret@example.invalid/db"
            )
        await super().record_message(**kwargs)

    async def replace_announcement_reactions(
        self, message_id: int, reactions
    ) -> None:
        if message_id in self.fail_reaction_message_ids:
            raise RuntimeError(
                "write failed for "
                "postgresql://analytics_user:supersecret@example.invalid/db"
            )
        await super().replace_announcement_reactions(
            message_id, reactions
        )


class FakeChannel:
    def __init__(
        self,
        channel_id: int,
        messages=(),
        *,
        parent_id: int | None = None,
        threads=(),
        archived=(),
        history_error: Exception | None = None,
        archived_error: Exception | None = None,
        name: str | None = None,
        parent=None,
    ) -> None:
        self.id = channel_id
        self.parent_id = parent_id
        self.name = name
        self.parent = parent
        self._messages = list(messages)
        self.threads = list(threads)
        self._archived = list(archived)
        self.history_error = history_error
        self.archived_error = archived_error
        self.history_calls: list[dict] = []
        self.archived_calls: list[dict] = []

    def history(self, *, limit=None, oldest_first=None):
        self.history_calls.append(
            {"limit": limit, "oldest_first": oldest_first}
        )
        if self.history_error is not None:
            raise self.history_error

        async def iterate():
            for message in self._messages:
                yield message

        return iterate()

    def archived_threads(self, *, limit=None):
        self.archived_calls.append({"limit": limit})
        if self.archived_error is not None:
            raise self.archived_error

        async def iterate():
            for thread in self._archived:
                yield thread

        return iterate()


class FakeGuild:
    def __init__(self, guild_id: int, *, text_channels=(), forums=()) -> None:
        self.id = guild_id
        self.text_channels = list(text_channels)
        self.forums = list(forums)


class FakeClient:
    def __init__(self, guild) -> None:
        self.guild = guild
        self.handlers: dict = {}
        self.started_with: str | None = None
        self.closed = False

    def event(self, coro):
        self.handlers[coro.__name__] = coro
        return coro

    def get_guild(self, guild_id: int):
        if self.guild is not None and self.guild.id == guild_id:
            return self.guild
        return None

    async def start(self, token: str) -> None:
        self.started_with = token
        await self.handlers["on_ready"]()

    async def close(self) -> None:
        self.closed = True

    def is_closed(self) -> bool:
        return self.closed


class FakePool:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def make_message(
    *,
    message_id: int,
    channel,
    guild_id: int = ACTIVITY_GUILD_ID,
    author=None,
    webhook_id: int | None = None,
    message_type: discord.MessageType = discord.MessageType.default,
    content: str = "本文",
    created_at: datetime = POSTED_AT,
    reactions: list | None = None,
):
    return SimpleNamespace(
        id=message_id,
        guild=SimpleNamespace(id=guild_id),
        channel=SimpleNamespace(
            id=channel.id,
            parent_id=getattr(channel, "parent_id", None),
        ),
        author=author or make_author(),
        webhook_id=webhook_id,
        type=message_type,
        content=content,
        created_at=created_at,
        reactions=list(reactions or []),
    )


class BackfillActivityTests(unittest.TestCase):
    def run_with_fakes(
        self,
        config: Config,
        *,
        guild,
        database: FakeAnalyticsDatabase | None = None,
        client=None,
        history_factory=None,
    ):
        database = database or FakeAnalyticsDatabase()
        pool = FakePool()
        client = client or FakeClient(guild)
        opened_urls: list[str] = []

        async def fake_open_pool(url: str):
            opened_urls.append(url)
            return pool

        with mock.patch(
            "tools.backfill_activity.open_pool", new=fake_open_pool
        ), mock.patch(
            "tools.backfill_activity.AnalyticsDatabase",
            new=lambda _pool: database,
        ), mock.patch(
            "tools.backfill_activity.create_client", new=lambda: client
        ):
            code = run_backfill(config, history_factory=history_factory)
        return code, database, client, pool, opened_urls

    def test_text_channel_and_archived_thread_messages_are_processed(
        self,
    ) -> None:
        config = make_config()
        text = FakeChannel(300)
        active_thread = FakeChannel(302, parent_id=300)
        archived_thread = FakeChannel(301, parent_id=300)
        text.threads = [active_thread]
        text._archived = [archived_thread]
        text._messages = [
            make_message(
                message_id=1, channel=text, content="秘密の本文"
            ),
            make_message(message_id=2, channel=text),
        ]
        active_thread._messages = [
            make_message(message_id=4, channel=active_thread)
        ]
        archived_thread._messages = [
            make_message(message_id=3, channel=archived_thread)
        ]
        guild = FakeGuild(ACTIVITY_GUILD_ID, text_channels=[text])

        with self.assertLogs(
            "rga_assistant.backfill_activity", level="INFO"
        ) as logs:
            code, database, client, pool, urls = self.run_with_fakes(
                config, guild=guild
            )

        self.assertEqual(code, 0)
        self.assertEqual(client.started_with, "token")
        self.assertTrue(client.closed)
        self.assertTrue(pool.closed)
        self.assertEqual(
            urls, ["postgresql://example.invalid/analytics"]
        )
        self.assertTrue(database.initialized)
        self.assertEqual(
            text.history_calls,
            [{"limit": None, "oldest_first": True}],
        )
        self.assertEqual(text.archived_calls, [{"limit": None}])
        self.assertEqual(
            active_thread.history_calls,
            [{"limit": None, "oldest_first": True}],
        )
        self.assertEqual(
            archived_thread.history_calls,
            [{"limit": None, "oldest_first": True}],
        )
        recorded = sorted(
            kwargs["message_id"]
            for _args, kwargs in database.calls_named("record_message")
        )
        self.assertEqual(recorded, [1, 2, 3, 4])
        self.assertEqual(
            database.calls_named("record_announcement"), []
        )
        output = "\n".join(logs.output)
        self.assertIn("メッセージ=4件", output)
        self.assertIn("告知=0件", output)
        self.assertNotIn("秘密の本文", output)
        self.assertNotIn("Alice", output)

    def test_announcement_channel_body_calls_process_and_sync_reactions(
        self,
    ) -> None:
        config = make_config()
        announce = FakeChannel(ANNOUNCE_CHANNEL_ID)
        announce_thread = FakeChannel(
            201, parent_id=ANNOUNCE_CHANNEL_ID
        )
        announce.threads = [announce_thread]
        announce._messages = [
            make_message(
                message_id=10,
                channel=announce,
                author=make_author(
                    user_id=2001, display_name="告知Bot", bot=True
                ),
                content="告知タイトル",
                reactions=[
                    FakeReaction(
                        "👍",
                        [make_author(user_id=1001, display_name="Alice")],
                    )
                ],
            )
        ]
        announce_thread._messages = [
            make_message(message_id=11, channel=announce_thread)
        ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[announce]
        )

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_announcement"
                )
            ],
            [10],
        )
        self.assertEqual(
            database.calls_named("replace_announcement_reactions"),
            [((10, [(1001, "👍", "Alice")]), {})],
        )
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [11],
        )

    def test_event_channel_body_is_imported_as_event_kind(self) -> None:
        config = make_config(event_channel_ids=(EVENT_CHANNEL_ID,))
        event = FakeChannel(EVENT_CHANNEL_ID)
        event._messages = [
            make_message(
                message_id=30,
                channel=event,
                author=make_author(
                    user_id=2003, display_name="イベントBot", bot=True
                ),
                content="イベント告知",
                reactions=[
                    FakeReaction(
                        "🎉",
                        [make_author(user_id=1001, display_name="Alice")],
                    )
                ],
            )
        ]
        guild = FakeGuild(ACTIVITY_GUILD_ID, text_channels=[event])

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        recorded = database.calls_named("record_announcement")
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0][1]["message_id"], 30)
        self.assertEqual(recorded[0][1]["kind"], "event")
        self.assertEqual(recorded[0][1]["language"], "ja")
        self.assertEqual(
            database.calls_named("replace_announcement_reactions"),
            [((30, [(1001, "🎉", "Alice")]), {})],
        )

    def test_forbidden_channel_is_skipped_and_others_continue(
        self,
    ) -> None:
        config = make_config()
        forbidden = FakeChannel(300, history_error=make_forbidden())
        ok = FakeChannel(301)
        ok._messages = [make_message(message_id=20, channel=ok)]
        forum = FakeChannel(400, archived_error=make_forbidden())
        forum_thread = FakeChannel(401, parent_id=400)
        forum.threads = [forum_thread]
        forum_thread._messages = [
            make_message(message_id=21, channel=forum_thread)
        ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID,
            text_channels=[forbidden, ok],
            forums=[forum],
        )

        with self.assertLogs(
            "rga_assistant.backfill_activity", level="INFO"
        ) as logs:
            code, database, _client, _pool, _urls = self.run_with_fakes(
                config, guild=guild
            )

        self.assertEqual(code, 0)
        recorded = sorted(
            kwargs["message_id"]
            for _args, kwargs in database.calls_named("record_message")
        )
        self.assertEqual(recorded, [20, 21])
        output = "\n".join(logs.output)
        self.assertIn("スキップ", output)
        self.assertIn("channel_id=300", output)
        self.assertIn("channel_id=400", output)

    def test_summary_counts_are_logged_and_returned(self) -> None:
        config = make_config()
        text = FakeChannel(300)
        text._messages = [
            make_message(message_id=1, channel=text),
            make_message(message_id=2, channel=text),
        ]
        announce = FakeChannel(ANNOUNCE_CHANNEL_ID)
        announce._messages = [
            make_message(
                message_id=3,
                channel=announce,
                author=make_author(bot=True),
            )
        ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[text, announce]
        )
        stdout = io.StringIO()

        with self.assertLogs(
            "rga_assistant.backfill_activity", level="INFO"
        ) as logs, redirect_stdout(stdout):
            code, _database, _client, _pool, _urls = (
                self.run_with_fakes(config, guild=guild)
            )

        self.assertEqual(code, 0)
        output = "\n".join(logs.output)
        self.assertIn("メッセージ=3件", output)
        self.assertIn("告知=1件", output)
        self.assertIn("メッセージ 3件", stdout.getvalue())
        self.assertIn("告知 1件", stdout.getvalue())

    def test_disabled_config_returns_1_without_connecting(self) -> None:
        for overrides in (
            {"analytics_database_url": None},
            {"activity_guild_id": None},
        ):
            with self.subTest(overrides=overrides):
                config = make_config(**overrides)
                stderr = io.StringIO()
                with mock.patch(
                    "tools.backfill_activity.create_client",
                    side_effect=AssertionError("must not connect"),
                ), mock.patch(
                    "tools.backfill_activity.open_pool",
                    side_effect=AssertionError("must not open"),
                ), redirect_stderr(stderr):
                    code = run_backfill(config)
                self.assertEqual(code, 1)
                self.assertIn("分析機能が無効", stderr.getvalue())

    def test_history_factory_replaces_channel_history(self) -> None:
        config = make_config()
        channel = FakeChannel(300)
        message = make_message(message_id=30, channel=channel)
        calls: list[int] = []

        def history_factory(target):
            calls.append(target.id)

            async def iterate():
                yield message

            return iterate()

        guild = FakeGuild(ACTIVITY_GUILD_ID, text_channels=[channel])

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild, history_factory=history_factory
        )

        self.assertEqual(code, 0)
        self.assertEqual(calls, [300])
        self.assertEqual(channel.history_calls, [])
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [30],
        )

    def test_forum_active_and_archived_threads_are_deduped(self) -> None:
        config = make_config()
        forum = FakeChannel(400)
        thread_one = FakeChannel(401, parent_id=400)
        thread_two = FakeChannel(402, parent_id=400)
        forum.threads = [thread_one]
        forum._archived = [thread_one, thread_two]
        thread_one._messages = [
            make_message(message_id=40, channel=thread_one)
        ]
        thread_two._messages = [
            make_message(message_id=41, channel=thread_two)
        ]
        guild = FakeGuild(ACTIVITY_GUILD_ID, forums=[forum])

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(len(thread_one.history_calls), 1)
        self.assertEqual(len(thread_two.history_calls), 1)
        self.assertEqual(
            sorted(
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ),
            [40, 41],
        )

    def test_excluded_channel_and_its_threads_are_skipped(self) -> None:
        config = make_config(activity_excluded_channel_ids=(50,))
        excluded = FakeChannel(50)
        excluded_thread = FakeChannel(51, parent_id=50)
        excluded.threads = [excluded_thread]
        excluded._messages = [
            make_message(message_id=50, channel=excluded)
        ]
        excluded_thread._messages = [
            make_message(message_id=51, channel=excluded_thread)
        ]
        ok = FakeChannel(60)
        ok._messages = [make_message(message_id=60, channel=ok)]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[excluded, ok]
        )

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(excluded.history_calls, [])
        self.assertEqual(excluded_thread.history_calls, [])
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [60],
        )

    def test_messages_before_analytics_start_are_skipped(self) -> None:
        config = make_config()
        channel = FakeChannel(85, name="talkroom-1")
        channel._messages = [
            make_message(
                message_id=85,
                channel=channel,
                created_at=datetime(
                    2026, 8, 11, 14, 59, tzinfo=timezone.utc
                ),
            ),
            make_message(
                message_id=86,
                channel=channel,
                created_at=datetime(
                    2026, 8, 12, 0, 0, tzinfo=timezone(timedelta(hours=9))
                ),
            ),
        ]
        guild = FakeGuild(ACTIVITY_GUILD_ID, text_channels=[channel])

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [86],
        )

    def test_ticket_and_closed_channels_are_skipped_by_default(self) -> None:
        config = make_config()
        ticket = FakeChannel(70, name="ticket-0042")
        closed = FakeChannel(71, name="closed-0004")
        ticket_thread = FakeChannel(72, parent_id=70, name="相談")
        ticket_thread.parent = ticket
        ticket.threads = [ticket_thread]
        ok = FakeChannel(80, name="talkroom-1")
        for channel, message_id in (
            (ticket, 70),
            (closed, 71),
            (ticket_thread, 72),
            (ok, 80),
        ):
            channel._messages = [
                make_message(message_id=message_id, channel=channel)
            ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[ticket, closed, ok]
        )

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(ticket.history_calls, [])
        self.assertEqual(closed.history_calls, [])
        self.assertEqual(ticket_thread.history_calls, [])
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [80],
        )

    def test_excluded_announcement_channel_still_backfills_announcements_only(
        self,
    ) -> None:
        config = make_config(
            activity_excluded_channel_ids=(ANNOUNCE_CHANNEL_ID,)
        )
        announce = FakeChannel(ANNOUNCE_CHANNEL_ID)
        announce_thread = FakeChannel(
            201, parent_id=ANNOUNCE_CHANNEL_ID
        )
        announce.threads = [announce_thread]
        announce._messages = [
            make_message(
                message_id=10,
                channel=announce,
                author=make_author(
                    user_id=1001, display_name="Alice"
                ),
                content="告知タイトル",
                reactions=[
                    FakeReaction(
                        "👍",
                        [
                            make_author(
                                user_id=1002, display_name="Bob"
                            )
                        ],
                    )
                ],
            )
        ]
        announce_thread._messages = [
            make_message(message_id=11, channel=announce_thread)
        ]
        normal = FakeChannel(300)
        normal._messages = [
            make_message(message_id=12, channel=normal)
        ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[announce, normal]
        )

        code, database, _client, _pool, _urls = self.run_with_fakes(
            config, guild=guild
        )

        self.assertEqual(code, 0)
        self.assertEqual(len(announce.history_calls), 1)
        self.assertEqual(announce_thread.history_calls, [])
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_announcement"
                )
            ],
            [10],
        )
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [12],
        )
        self.assertEqual(
            database.calls_named("replace_announcement_reactions"),
            [((10, [(1002, "👍", "Bob")]), {})],
        )
        self.assertEqual(
            database.calls_named("upsert_user"),
            [((1001, "Alice"), {"avatar_url": None})],
        )

    def test_message_write_failure_counts_failure_and_returns_1(
        self,
    ) -> None:
        config = make_config()
        channel = FakeChannel(300)
        channel._messages = [
            make_message(message_id=1, channel=channel),
            make_message(message_id=2, channel=channel),
        ]
        guild = FakeGuild(ACTIVITY_GUILD_ID, text_channels=[channel])
        database = FailingWriteDatabase(fail_message_ids=(1,))
        stdout = io.StringIO()

        with self.assertLogs(
            "rga_assistant.backfill_activity", level="INFO"
        ) as logs, redirect_stdout(stdout):
            code, _database, _client, _pool, _urls = (
                self.run_with_fakes(
                    config, guild=guild, database=database
                )
            )

        self.assertEqual(code, 1)
        output = "\n".join(logs.output)
        self.assertIn("message_id=1", output)
        self.assertIn("RuntimeError", output)
        self.assertIn("失敗", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)
        stdout_text = stdout.getvalue()
        self.assertIn("バックフィル失敗", stdout_text)
        self.assertIn("メッセージ 1件", stdout_text)
        self.assertIn("失敗 1件", stdout_text)
        self.assertNotIn("バックフィル完了", stdout_text)
        self.assertEqual(
            [
                kwargs["message_id"]
                for _args, kwargs in database.calls_named(
                    "record_message"
                )
            ],
            [2],
        )
        self.assertIn("メッセージ=1件", output)
        self.assertIn("失敗=1件", output)

    def test_reaction_sync_failure_counts_failure_and_returns_1(
        self,
    ) -> None:
        config = make_config()
        announce = FakeChannel(ANNOUNCE_CHANNEL_ID)
        announce._messages = [
            make_message(
                message_id=10,
                channel=announce,
                author=make_author(
                    user_id=2001, display_name="告知Bot", bot=True
                ),
                content="告知",
                reactions=[
                    FakeReaction(
                        "👍",
                        [
                            make_author(
                                user_id=1001, display_name="Alice"
                            )
                        ],
                    )
                ],
            )
        ]
        guild = FakeGuild(
            ACTIVITY_GUILD_ID, text_channels=[announce]
        )
        database = FailingWriteDatabase(
            fail_reaction_message_ids=(10,)
        )
        stdout = io.StringIO()

        with self.assertLogs(
            "rga_assistant.backfill_activity", level="INFO"
        ) as logs, redirect_stdout(stdout):
            code, _database, _client, _pool, _urls = (
                self.run_with_fakes(
                    config, guild=guild, database=database
                )
            )

        self.assertEqual(code, 1)
        output = "\n".join(logs.output)
        self.assertIn("告知リアクションの同期に失敗しました", output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)
        stdout_text = stdout.getvalue()
        self.assertIn("バックフィル失敗", stdout_text)
        self.assertIn("告知 0件", stdout_text)
        self.assertIn("失敗 1件", stdout_text)
        self.assertNotIn("バックフィル完了", stdout_text)
        self.assertIn("失敗=1件", output)

    def test_create_client_uses_required_intents(self) -> None:
        client = create_client()
        self.assertTrue(client.intents.guilds)
        self.assertTrue(client.intents.messages)
        self.assertTrue(client.intents.message_content)
        self.assertTrue(client.intents.members)

    def test_missing_guild_returns_1_and_closes_pool(self) -> None:
        config = make_config()
        with self.assertLogs(
            "rga_assistant.backfill_activity", level="ERROR"
        ) as logs:
            code, _database, client, pool, _urls = (
                self.run_with_fakes(config, guild=None)
            )
        self.assertEqual(code, 1)
        self.assertTrue(client.closed)
        self.assertTrue(pool.closed)
        self.assertIn("対象ギルド", "\n".join(logs.output))

    def test_connection_failure_returns_1_without_logging_token(
        self,
    ) -> None:
        class FailingClient(FakeClient):
            async def start(self, token: str) -> None:
                raise discord.LoginFailure("Improper token has been passed.")

        config = make_config()
        client = FailingClient(None)
        with self.assertLogs(
            "rga_assistant.backfill_activity", level="ERROR"
        ) as logs:
            code, _database, _client, pool, _urls = (
                self.run_with_fakes(config, guild=None, client=client)
            )
        self.assertEqual(code, 1)
        self.assertTrue(pool.closed)
        output = "\n".join(logs.output)
        self.assertIn("LoginFailure", output)
        self.assertNotIn("Improper token", output)
        self.assertNotIn("token", output)

    def test_open_pool_failure_logs_class_name_and_returns_1(
        self,
    ) -> None:
        secret_url = (
            "postgresql://analytics_user:supersecret@example.invalid/analytics"
        )
        config = make_config(analytics_database_url=secret_url)

        async def failing_open_pool(url: str):
            raise RuntimeError(f"could not connect to {url}")

        with mock.patch(
            "tools.backfill_activity.open_pool", new=failing_open_pool
        ), self.assertLogs(
            "rga_assistant.backfill_activity", level="ERROR"
        ) as logs:
            code = run_backfill(config)
        self.assertEqual(code, 1)
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)

    def test_initialize_failure_logs_class_name_closes_pool_and_returns_1(
        self,
    ) -> None:
        secret_url = (
            "postgresql://analytics_user:supersecret@example.invalid/analytics"
        )
        config = make_config(analytics_database_url=secret_url)
        pool = FakePool()

        class FailingDatabase:
            def __init__(self, _pool) -> None:
                pass

            async def initialize(self) -> None:
                raise RuntimeError(f"schema failed on {secret_url}")

        with mock.patch(
            "tools.backfill_activity.open_pool",
            new=mock.AsyncMock(return_value=pool),
        ), mock.patch(
            "tools.backfill_activity.AnalyticsDatabase",
            new=FailingDatabase,
        ), self.assertLogs(
            "rga_assistant.backfill_activity", level="ERROR"
        ) as logs:
            code = run_backfill(config)
        self.assertEqual(code, 1)
        self.assertTrue(pool.closed)
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("supersecret", output)
        self.assertNotIn("postgresql://", output)

    def test_main_runs_backfill_with_loaded_config(self) -> None:
        config = make_config()
        with mock.patch(
            "tools.backfill_activity.load_config", return_value=config
        ), mock.patch(
            "tools.backfill_activity.run_backfill", return_value=0
        ) as run_mock:
            code = main([])
        self.assertEqual(code, 0)
        run_mock.assert_called_once_with(config)


if __name__ == "__main__":
    unittest.main()
