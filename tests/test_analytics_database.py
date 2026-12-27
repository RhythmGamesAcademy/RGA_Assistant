import os
import unittest
from datetime import date, datetime, timedelta, timezone

from analytics_database import AnalyticsDatabase
from database import ensure_compatible_event_loop_policy, open_pool

ensure_compatible_event_loop_policy()

TEST_DATABASE_URL = os.getenv("RGA_TEST_ANALYTICS_DATABASE_URL")

requires_database = unittest.skipUnless(
    TEST_DATABASE_URL,
    "RGA_TEST_ANALYTICS_DATABASE_URL is not set; skipping PostgreSQL-backed tests.",
)


@requires_database
class AnalyticsDatabaseWriteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = await open_pool(TEST_DATABASE_URL)
        self.database = AnalyticsDatabase(self.pool)
        await self.database.initialize()
        async with self.pool.connection() as connection:
            await connection.execute(
                "TRUNCATE messages, users, announcements, "
                "announcement_reactions CASCADE"
            )

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def _count(self, table: str) -> int:
        async with self.pool.connection() as connection:
            cursor = await connection.execute(
                f"SELECT count(*) AS count FROM {table}"
            )
            row = await cursor.fetchone()
        return int(row["count"])

    async def _fetch_all(self, query: str, params: tuple = ()):
        async with self.pool.connection() as connection:
            cursor = await connection.execute(query, params)
            return await cursor.fetchall()

    async def test_record_message_ignores_duplicate_message_id(self) -> None:
        posted_at = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)
        await self.database.record_message(
            message_id=1001,
            guild_id=10,
            channel_id=20,
            user_id=30,
            posted_at=posted_at,
        )
        await self.database.record_message(
            message_id=1001,
            guild_id=99,
            channel_id=98,
            user_id=97,
            posted_at=datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(await self._count("messages"), 1)
        rows = await self._fetch_all(
            "SELECT guild_id, channel_id, user_id, posted_at FROM messages"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["guild_id"], 10)
        self.assertEqual(rows[0]["channel_id"], 20)
        self.assertEqual(rows[0]["user_id"], 30)
        self.assertEqual(rows[0]["posted_at"], posted_at)

    async def test_record_message_stores_unique_messages(self) -> None:
        await self.database.record_message(
            message_id=1001,
            guild_id=10,
            channel_id=20,
            user_id=30,
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
        )
        await self.database.record_message(
            message_id=1002,
            guild_id=10,
            channel_id=20,
            user_id=31,
            posted_at=datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(await self._count("messages"), 2)

    async def test_upsert_user_updates_display_name_and_avatar(self) -> None:
        await self.database.upsert_user(
            30, "太郎", avatar_url="https://cdn.discordapp.com/avatars/30/a.png"
        )
        await self.database.upsert_user(30, "太郎（更新）")
        self.assertEqual(await self._count("users"), 1)
        rows = await self._fetch_all(
            "SELECT user_id, display_name, avatar_url FROM users"
        )
        self.assertEqual(rows[0]["user_id"], 30)
        self.assertEqual(rows[0]["display_name"], "太郎（更新）")
        self.assertEqual(
            rows[0]["avatar_url"], "https://cdn.discordapp.com/avatars/30/a.png"
        )

        await self.database.upsert_user(
            30, "太郎（更新）", avatar_url="https://cdn.discordapp.com/avatars/30/b.png"
        )
        rows = await self._fetch_all("SELECT avatar_url FROM users")
        self.assertEqual(
            rows[0]["avatar_url"], "https://cdn.discordapp.com/avatars/30/b.png"
        )

    async def test_update_user_display_name_does_not_create_user(self) -> None:
        await self.database.update_user_display_name(30, "未登録")
        self.assertEqual(await self._count("users"), 0)

        await self.database.upsert_user(
            30, "太郎", avatar_url="https://cdn.discordapp.com/avatars/30/a.png"
        )
        await self.database.update_user_display_name(30, "花子")
        rows = await self._fetch_all(
            "SELECT display_name, avatar_url FROM users"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["display_name"], "花子")
        self.assertEqual(
            rows[0]["avatar_url"], "https://cdn.discordapp.com/avatars/30/a.png"
        )

        await self.database.update_user_display_name(
            30,
            "花子",
            avatar_url="https://cdn.discordapp.com/avatars/30/b.png",
        )
        rows = await self._fetch_all("SELECT avatar_url FROM users")
        self.assertEqual(
            rows[0]["avatar_url"], "https://cdn.discordapp.com/avatars/30/b.png"
        )

    async def test_record_announcement_is_idempotent(self) -> None:
        posted_at = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="初回投稿者",
            posted_at=posted_at,
            excerpt="初回の抜粋",
        )
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="別の投稿者",
            posted_at=posted_at,
            excerpt="別の抜粋",
        )
        self.assertEqual(await self._count("announcements"), 1)
        rows = await self._fetch_all(
            "SELECT author_name, excerpt, deleted_at FROM announcements "
            "WHERE message_id = %s",
            (2001,),
        )
        self.assertEqual(rows[0]["author_name"], "初回投稿者")
        self.assertEqual(rows[0]["excerpt"], "初回の抜粋")
        self.assertIsNone(rows[0]["deleted_at"])

    async def test_record_announcement_preserves_deleted_at(self) -> None:
        posted_at = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="初回投稿者",
            posted_at=posted_at,
            excerpt="初回の抜粋",
        )
        await self.database.mark_announcement_deleted(2001)
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="別の投稿者",
            posted_at=posted_at,
            excerpt="別の抜粋",
        )
        self.assertEqual(await self._count("announcements"), 1)
        rows = await self._fetch_all(
            "SELECT author_name, excerpt, deleted_at FROM announcements "
            "WHERE message_id = %s",
            (2001,),
        )
        self.assertIsNotNone(rows[0]["deleted_at"])
        self.assertEqual(rows[0]["author_name"], "初回投稿者")
        self.assertEqual(rows[0]["excerpt"], "初回の抜粋")

    async def test_add_reaction_is_idempotent_and_remove_reaction_removes(self) -> None:
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="告知主",
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
            excerpt="告知の抜粋",
        )
        await self.database.add_reaction(
            message_id=2001,
            user_id=60,
            emoji="👍",
            display_name="太郎",
        )
        await self.database.add_reaction(
            message_id=2001,
            user_id=60,
            emoji="👍",
            display_name="太郎",
        )
        self.assertEqual(await self._count("announcement_reactions"), 1)
        users = await self._fetch_all(
            "SELECT user_id, display_name FROM users WHERE user_id = %s",
            (60,),
        )
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0]["display_name"], "太郎")

        await self.database.remove_reaction(
            message_id=2001,
            user_id=60,
            emoji="👍",
        )
        self.assertEqual(await self._count("announcement_reactions"), 0)

    async def test_add_reaction_ignores_unregistered_announcement(self) -> None:
        await self.database.add_reaction(
            message_id=9999,
            user_id=60,
            emoji="👍",
            display_name="太郎",
        )
        self.assertEqual(await self._count("announcement_reactions"), 0)
        self.assertEqual(await self._count("users"), 0)

    async def test_replace_announcement_reactions_ignores_unregistered(self) -> None:
        await self.database.replace_announcement_reactions(
            9999,
            [(70, "👍", "太郎")],
        )
        self.assertEqual(await self._count("announcement_reactions"), 0)
        self.assertEqual(await self._count("users"), 0)

    async def test_replace_announcement_reactions_replaces_set(self) -> None:
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="告知主",
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
            excerpt="告知の抜粋",
        )
        await self.database.replace_announcement_reactions(
            2001,
            [
                (70, "👍", "太郎"),
                (80, "❤️", "花子"),
                (70, "👍", "太郎"),
            ],
        )
        self.assertEqual(await self._count("announcement_reactions"), 2)

        # Re-running with the same set keeps the same row count.
        await self.database.replace_announcement_reactions(
            2001,
            [
                (70, "👍", "太郎"),
                (80, "❤️", "花子"),
            ],
        )
        self.assertEqual(await self._count("announcement_reactions"), 2)

        await self.database.replace_announcement_reactions(
            2001,
            [
                (80, "❤️", "花子（更新）"),
                (90, "🔥", "次郎"),
            ],
        )
        rows = await self._fetch_all(
            "SELECT user_id, emoji FROM announcement_reactions "
            "WHERE message_id = %s ORDER BY user_id, emoji",
            (2001,),
        )
        self.assertEqual(
            [(row["user_id"], row["emoji"]) for row in rows],
            [(80, "❤️"), (90, "🔥")],
        )
        users = await self._fetch_all(
            "SELECT user_id, display_name FROM users WHERE user_id = %s",
            (80,),
        )
        self.assertEqual(users[0]["display_name"], "花子（更新）")

    async def test_mark_announcement_deleted_sets_deleted_at(self) -> None:
        await self.database.record_announcement(
            message_id=2001,
            channel_id=40,
            author_id=50,
            author_name="告知主",
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
            excerpt="告知の抜粋",
        )
        await self.database.mark_announcement_deleted(2001)
        rows = await self._fetch_all(
            "SELECT deleted_at FROM announcements WHERE message_id = %s",
            (2001,),
        )
        self.assertIsNotNone(rows[0]["deleted_at"])


@requires_database
class AnalyticsDatabaseReadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = await open_pool(TEST_DATABASE_URL)
        self.database = AnalyticsDatabase(self.pool)
        await self.database.initialize()
        async with self.pool.connection() as connection:
            await connection.execute(
                "TRUNCATE messages, users, announcements, "
                "announcement_reactions CASCADE"
            )
        self._next_message_id = 50000

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def _add_message(
        self,
        *,
        user_id: int,
        posted_at: datetime,
        guild_id: int = 10,
        channel_id: int = 20,
    ) -> None:
        self._next_message_id += 1
        await self.database.record_message(
            message_id=self._next_message_id,
            guild_id=guild_id,
            channel_id=channel_id,
            user_id=user_id,
            posted_at=posted_at,
        )

    async def _add_announcement(
        self,
        *,
        message_id: int,
        posted_at: datetime,
        excerpt: str,
        channel_id: int = 40,
        author_id: int = 50,
        author_name: str = "告知主",
        kind: str = "announcement",
        language: str = "ja",
    ) -> None:
        await self.database.record_announcement(
            message_id=message_id,
            channel_id=channel_id,
            author_id=author_id,
            author_name=author_name,
            posted_at=posted_at,
            excerpt=excerpt,
            kind=kind,
            language=language,
        )

    async def _seed_announcements(self) -> None:
        await self._add_announcement(
            message_id=4001,
            posted_at=datetime(2026, 12, 24, 3, 0, tzinfo=timezone.utc),
            excerpt="12月24日",
        )
        await self._add_announcement(
            message_id=4002,
            posted_at=datetime(2026, 12, 25, 13, 0, tzinfo=timezone.utc),
            excerpt="12月25日",
        )
        await self._add_announcement(
            message_id=4003,
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
            excerpt="12月26日A",
        )
        await self._add_announcement(
            message_id=4004,
            posted_at=datetime(2026, 12, 26, 5, 0, tzinfo=timezone.utc),
            excerpt="12月26日B",
            author_id=51,
            author_name="別の人",
        )
        await self._add_announcement(
            message_id=4005,
            posted_at=datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc),
            excerpt="削除済み",
        )

        # 4001: five different users react with the same emoji.
        for user_id in range(60, 65):
            await self.database.add_reaction(
                message_id=4001,
                user_id=user_id,
                emoji="👍",
                display_name=f"ユーザー{user_id}",
            )
        # 4003: one user reacts with two emojis; two other users react once.
        await self.database.add_reaction(
            message_id=4003, user_id=60, emoji="👍", display_name="ユーザー60"
        )
        await self.database.add_reaction(
            message_id=4003, user_id=60, emoji="❤️", display_name="ユーザー60"
        )
        await self.database.add_reaction(
            message_id=4003, user_id=61, emoji="👍", display_name="ユーザー61"
        )
        await self.database.add_reaction(
            message_id=4003, user_id=62, emoji="🔥", display_name="ユーザー62"
        )
        # 4004: three different users react with the same emoji.
        for user_id in (61, 62, 63):
            await self.database.add_reaction(
                message_id=4004,
                user_id=user_id,
                emoji="👍",
                display_name=f"ユーザー{user_id}",
            )
        # 4005: deleted announcements must not be returned or counted.
        for user_id in range(70, 80):
            await self.database.add_reaction(
                message_id=4005,
                user_id=user_id,
                emoji="👍",
                display_name=f"ユーザー{user_id}",
            )
        await self.database.mark_announcement_deleted(4005)

    async def test_fetch_day_activity_uses_jst_day_boundaries(self) -> None:
        # 14:59 UTC is 23:59 JST on 12/25; 15:00 UTC is 00:00 JST on 12/26.
        await self._add_message(
            user_id=30,
            posted_at=datetime(2026, 12, 25, 14, 59, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=31,
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=30,
            posted_at=datetime(2026, 12, 25, 15, 30, tzinfo=timezone.utc),
        )
        # Other guild's message on JST 12/26 must not be counted.
        await self._add_message(
            user_id=32,
            posted_at=datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc),
            guild_id=99,
        )

        day25 = await self.database.fetch_day_activity(10, date(2026, 12, 25))
        day26 = await self.database.fetch_day_activity(10, date(2026, 12, 26))
        empty = await self.database.fetch_day_activity(10, date(2026, 12, 24))

        self.assertEqual(day25, {"message_count": 1, "active_users": 1})
        self.assertEqual(day26, {"message_count": 2, "active_users": 2})
        self.assertEqual(empty, {"message_count": 0, "active_users": 0})

    async def test_fetch_period_summary_counts_and_top_day(self) -> None:
        await self._add_message(
            user_id=30,
            posted_at=datetime(2026, 12, 25, 14, 59, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=30,
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=31,
            posted_at=datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=32,
            posted_at=datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=30,
            posted_at=datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
            guild_id=99,
        )

        one_day = await self.database.fetch_period_summary(
            10, date(2026, 12, 26), date(2026, 12, 26)
        )
        two_days = await self.database.fetch_period_summary(
            10, date(2026, 12, 25), date(2026, 12, 26)
        )

        self.assertEqual(
            one_day,
            {
                "message_count": 2,
                "active_users": 2,
                "top_day": date(2026, 12, 26),
                "top_day_message_count": 2,
            },
        )
        self.assertEqual(
            two_days,
            {
                "message_count": 3,
                "active_users": 2,
                "top_day": date(2026, 12, 26),
                "top_day_message_count": 2,
            },
        )

    async def test_fetch_period_summary_top_day_tie_prefers_earliest(self) -> None:
        for posted_at in (
            datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 24, 2, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 25, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 26, 1, 0, tzinfo=timezone.utc),
        ):
            await self._add_message(user_id=30, posted_at=posted_at)

        summary = await self.database.fetch_period_summary(
            10, date(2026, 12, 24), date(2026, 12, 26)
        )
        self.assertEqual(summary["message_count"], 5)
        self.assertEqual(summary["top_day"], date(2026, 12, 24))
        self.assertEqual(summary["top_day_message_count"], 2)

    async def test_fetch_period_summary_empty_period(self) -> None:
        summary = await self.database.fetch_period_summary(
            10, date(2026, 12, 26), date(2026, 12, 26)
        )
        self.assertEqual(
            summary,
            {
                "message_count": 0,
                "active_users": 0,
                "top_day": None,
                "top_day_message_count": 0,
            },
        )

    async def test_fetch_message_ranking_orders_by_message_count(self) -> None:
        today = date(2026, 12, 26)
        start_date = today - timedelta(days=29)
        avatar_202 = "https://cdn.discordapp.com/avatars/202/x.png?size=128"
        await self.database.upsert_user(201, "先輩")
        await self.database.upsert_user(202, "多弁", avatar_url=avatar_202)
        await self.database.upsert_user(204, "同点")
        await self.database.upsert_user(205, "九日")

        base = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)

        # 201: 11 messages in the window.
        for offset in range(11):
            await self._add_message(user_id=201, posted_at=base - timedelta(days=offset))

        # 202: 12 messages in the window.
        for offset in range(10):
            await self._add_message(user_id=202, posted_at=base - timedelta(days=offset))
        await self._add_message(
            user_id=202, posted_at=datetime(2026, 12, 26, 4, 0, tzinfo=timezone.utc)
        )
        await self._add_message(
            user_id=202, posted_at=datetime(2026, 12, 26, 5, 0, tzinfo=timezone.utc)
        )

        # 203: unregistered user, 10 messages -> display_name falls back to
        # user_id::text; ties with 204, ordered by user_id.
        for offset in range(10):
            await self._add_message(user_id=203, posted_at=base - timedelta(days=offset))

        # 204: 10 messages.
        for offset in range(10):
            await self._add_message(user_id=204, posted_at=base - timedelta(days=offset))

        # 205: 8 messages in 12/19-12/26 + JST 11/27 (today - 29) = 9 messages.
        # The JST 11/26 message is outside the 30-day window.
        for offset in range(8):
            await self._add_message(user_id=205, posted_at=base - timedelta(days=offset))
        await self._add_message(
            user_id=205,
            posted_at=datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc),
        )
        await self._add_message(
            user_id=205,
            posted_at=datetime(2026, 11, 26, 14, 59, tzinfo=timezone.utc),
        )

        # Other guild's messages must not affect guild 10.
        for offset in range(10):
            await self._add_message(
                user_id=206,
                posted_at=base - timedelta(days=offset),
                guild_id=99,
            )

        expected = [
            {
                "user_id": 202,
                "display_name": "多弁",
                "avatar_url": avatar_202,
                "message_count": 12,
            },
            {
                "user_id": 201,
                "display_name": "先輩",
                "avatar_url": None,
                "message_count": 11,
            },
            {
                "user_id": 203,
                "display_name": "203",
                "avatar_url": None,
                "message_count": 10,
            },
            {
                "user_id": 204,
                "display_name": "同点",
                "avatar_url": None,
                "message_count": 10,
            },
            {
                "user_id": 205,
                "display_name": "九日",
                "avatar_url": None,
                "message_count": 9,
            },
        ]
        self.assertEqual(
            await self.database.fetch_message_ranking(
                10, start_date, today
            ),
            expected,
        )
        self.assertEqual(
            await self.database.fetch_message_ranking(
                10, start_date, today, limit=2
            ),
            expected[:2],
        )
        self.assertEqual(
            await self.database.fetch_message_ranking(
                10, start_date, today, limit=3
            ),
            expected[:3],
        )

    async def test_fetch_announcements_merges_within_one_hour_and_filters_language(
        self,
    ) -> None:
        # Channel 40 (ja): 5001 + 5002 are 30 minutes apart (merged),
        # 5003 is 61 minutes after 5002 (new group).
        await self._add_announcement(
            message_id=5001,
            posted_at=datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc),
            excerpt="日本語1",
        )
        await self._add_announcement(
            message_id=5002,
            posted_at=datetime(2026, 12, 25, 16, 30, tzinfo=timezone.utc),
            excerpt="日本語1補足",
        )
        await self._add_announcement(
            message_id=5003,
            posted_at=datetime(2026, 12, 25, 17, 31, tzinfo=timezone.utc),
            excerpt="日本語2",
        )
        # Channel 41 (en): 5004 + 5005 are 10 minutes apart (merged).
        await self._add_announcement(
            message_id=5004,
            posted_at=datetime(2026, 12, 25, 16, 10, tzinfo=timezone.utc),
            excerpt="English 1",
            channel_id=41,
            language="en",
        )
        await self._add_announcement(
            message_id=5005,
            posted_at=datetime(2026, 12, 25, 16, 20, tzinfo=timezone.utc),
            excerpt="English 1 follow-up",
            channel_id=41,
            language="en",
        )
        # Reactions across the merged ja group.
        await self.database.add_reaction(
            message_id=5001, user_id=60, emoji="👍", display_name="U60"
        )
        await self.database.add_reaction(
            message_id=5001, user_id=61, emoji="👍", display_name="U61"
        )
        await self.database.add_reaction(
            message_id=5002, user_id=60, emoji="❤️", display_name="U60"
        )
        await self.database.add_reaction(
            message_id=5002, user_id=62, emoji="👍", display_name="U62"
        )
        await self.database.add_reaction(
            message_id=5003, user_id=60, emoji="👍", display_name="U60"
        )
        # Reactions across the merged en group (same user, two emojis).
        await self.database.add_reaction(
            message_id=5004, user_id=63, emoji="🎉", display_name="U63"
        )
        await self.database.add_reaction(
            message_id=5005, user_id=63, emoji="🔥", display_name="U63"
        )

        ja = await self.database.fetch_announcements(
            10,
            date(2026, 12, 26),
            date(2026, 12, 26),
            language="ja",
        )
        self.assertEqual([item["message_id"] for item in ja], [5003, 5001])
        merged = ja[1]
        self.assertEqual(merged["posted_at"], datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(merged["excerpt"], "日本語1")
        self.assertEqual(merged["reaction_count"], 4)
        self.assertEqual(merged["unique_reactors"], 3)
        self.assertEqual(
            merged["reactions"],
            [
                {"emoji": "👍", "count": 3},
                {"emoji": "❤️", "count": 1},
            ],
        )
        self.assertEqual(ja[0]["reaction_count"], 1)

        en = await self.database.fetch_announcements(
            10,
            date(2026, 12, 26),
            date(2026, 12, 26),
            language="en",
        )
        self.assertEqual([item["message_id"] for item in en], [5004])
        self.assertEqual(en[0]["reaction_count"], 2)
        self.assertEqual(en[0]["unique_reactors"], 1)
        self.assertEqual(
            en[0]["reactions"],
            [
                {"emoji": "🎉", "count": 1},
                {"emoji": "🔥", "count": 1},
            ],
        )

        ja_only = await self.database.fetch_announcements_for_day(
            10, date(2026, 12, 26), language="ja"
        )
        self.assertEqual([item["message_id"] for item in ja_only], [5001, 5003])

    async def test_fetch_announcements_orders_filters_and_reactions(self) -> None:
        await self._seed_announcements()

        newest = await self.database.fetch_announcements(
            10, date(2026, 12, 26), date(2026, 12, 26)
        )
        self.assertEqual([item["message_id"] for item in newest], [4004, 4003])
        self.assertEqual(
            set(newest[1].keys()),
            {
                "message_id",
                "channel_id",
                "posted_at",
                "author_name",
                "excerpt",
                "reaction_count",
                "unique_reactors",
                "reactions",
            },
        )
        target = newest[1]
        self.assertEqual(target["channel_id"], 40)
        self.assertEqual(target["author_name"], "告知主")
        self.assertEqual(target["excerpt"], "12月26日A")
        self.assertEqual(
            target["posted_at"],
            datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc),
        )
        # Same user reacted with two emojis: breakdown has two rows,
        # reaction_count counts rows, unique_reactors counts users.
        self.assertEqual(target["reaction_count"], 4)
        self.assertEqual(target["unique_reactors"], 3)
        self.assertEqual(
            target["reactions"],
            [
                {"emoji": "👍", "count": 2},
                {"emoji": "❤️", "count": 1},
                {"emoji": "🔥", "count": 1},
            ],
        )

        by_reactions = await self.database.fetch_announcements(
            10, date(2026, 12, 26), date(2026, 12, 26), order="reactions"
        )
        self.assertEqual(
            [item["message_id"] for item in by_reactions], [4003, 4004]
        )
        self.assertEqual(by_reactions[0]["reaction_count"], 4)
        self.assertEqual(by_reactions[1]["reaction_count"], 3)

        all_time_newest = await self.database.fetch_announcements(
            10, None, date(2026, 12, 26)
        )
        self.assertEqual(
            [item["message_id"] for item in all_time_newest],
            [4004, 4003, 4002, 4001],
        )
        no_reactions = all_time_newest[2]
        self.assertEqual(no_reactions["reaction_count"], 0)
        self.assertEqual(no_reactions["unique_reactors"], 0)
        self.assertEqual(no_reactions["reactions"], [])

        all_time_reactions = await self.database.fetch_announcements(
            10, None, date(2026, 12, 26), order="reactions"
        )
        self.assertEqual(
            [item["message_id"] for item in all_time_reactions],
            [4001, 4003, 4004, 4002],
        )

        limited = await self.database.fetch_announcements(
            10, None, date(2026, 12, 26), limit=2, order="reactions"
        )
        self.assertEqual(
            [item["message_id"] for item in limited], [4001, 4003]
        )

    async def test_fetch_announcements_rejects_unknown_order(self) -> None:
        with self.assertRaises(ValueError):
            await self.database.fetch_announcements(
                10, None, date(2026, 12, 26), order="oldest"
            )

    async def test_fetch_announcements_for_day_returns_ascending_jst_day(
        self,
    ) -> None:
        await self._seed_announcements()

        day26 = await self.database.fetch_announcements_for_day(
            10, date(2026, 12, 26)
        )
        self.assertEqual([item["message_id"] for item in day26], [4003, 4004])
        self.assertEqual(day26[0]["reaction_count"], 4)
        self.assertEqual(day26[0]["unique_reactors"], 3)
        self.assertEqual(
            day26[0]["reactions"],
            [
                {"emoji": "👍", "count": 2},
                {"emoji": "❤️", "count": 1},
                {"emoji": "🔥", "count": 1},
            ],
        )
        self.assertEqual(day26[1]["reaction_count"], 3)

        day25 = await self.database.fetch_announcements_for_day(
            10, date(2026, 12, 25)
        )
        self.assertEqual([item["message_id"] for item in day25], [4002])

        day24 = await self.database.fetch_announcements_for_day(
            10, date(2026, 12, 24)
        )
        self.assertEqual([item["message_id"] for item in day24], [4001])

        empty = await self.database.fetch_announcements_for_day(
            10, date(2026, 12, 23)
        )
        self.assertEqual(empty, [])


if __name__ == "__main__":
    unittest.main()
