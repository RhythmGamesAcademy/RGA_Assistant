import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import discord

from analytics import (
    JST,
    ActivityCommands,
    build_announcements_embed,
    build_day_embed,
    build_ranking_embed,
    build_summary_embed,
)
from analytics_database import ANALYTICS_START_DATE


def embed_text(embed: discord.Embed) -> str:
    parts = [embed.title or "", embed.description or ""]
    if embed.footer.text:
        parts.append(embed.footer.text)
    for field in embed.fields:
        parts += [field.name, field.value]
    return "\n".join(parts)


POSTED_AT = datetime(2026, 12, 25, 15, 17, tzinfo=timezone.utc)


def make_announcement(**overrides) -> dict:
    announcement = {
        "message_id": 333,
        "channel_id": 222,
        "posted_at": POSTED_AT,
        "author_name": "広報太郎",
        "excerpt": "合宿の告知です",
        "reaction_count": 5,
        "unique_reactors": 3,
        "reactions": [
            {"emoji": "👍", "count": 3},
            {"emoji": "🎉", "count": 2},
        ],
    }
    announcement.update(overrides)
    return announcement


class SummaryEmbedTests(unittest.TestCase):
    def test_contains_totals_and_top_day(self) -> None:
        embed = build_summary_embed(
            "直近30日（2026-11-27〜2026-12-26）",
            {
                "message_count": 1234,
                "active_users": 42,
                "top_day": date(2026, 12, 20),
                "top_day_message_count": 88,
            },
        )
        text = embed_text(embed)
        self.assertIn("直近30日（2026-11-27〜2026-12-26）", text)
        self.assertIn("1234", text)
        self.assertIn("42", text)
        self.assertIn("2026-12-20", text)
        self.assertIn("88", text)
        self.assertNotIn("常連", text)

    def test_empty_summary_does_not_raise_and_says_no_data(self) -> None:
        embed = build_summary_embed(
            "直近30日",
            {
                "message_count": 0,
                "active_users": 0,
                "top_day": None,
                "top_day_message_count": 0,
            },
        )
        text = embed_text(embed)
        self.assertIn("ありません", text)
        self.assertEqual(embed.title, "活動サマリー")


class DayEmbedTests(unittest.TestCase):
    def test_contains_activity_and_announcements(self) -> None:
        embed = build_day_embed(
            date(2026, 12, 26),
            {"message_count": 321, "active_users": 17},
            [make_announcement()],
            999,
        )
        text = embed_text(embed)
        self.assertIn("2026-12-26", text)
        self.assertIn("321", text)
        self.assertIn("17", text)
        self.assertIn("広報太郎", text)
        self.assertIn("合宿の告知です", text)
        self.assertIn("延べ5件", text)
        self.assertIn("リアクションした人数: 3人", text)
        self.assertIn("👍 3", text)
        self.assertIn("00:17", text)
        self.assertIn(
            "https://discord.com/channels/999/222/333",
            text,
        )

    def test_zero_data_and_no_announcements(self) -> None:
        embed = build_day_embed(
            date(2026, 12, 26),
            {"message_count": 0, "active_users": 0},
            [],
            999,
        )
        text = embed_text(embed)
        self.assertIn("ありません", text)
        self.assertIn("0", text)


class RankingEmbedTests(unittest.TestCase):
    def test_lists_ranking_by_message_count(self) -> None:
        embed = build_ranking_embed(
            [
                {
                    "user_id": 1,
                    "display_name": "発言花子",
                    "message_count": 250,
                },
                {
                    "user_id": 2,
                    "display_name": "発言次郎",
                    "message_count": 40,
                },
            ],
            30,
        )
        text = embed_text(embed)
        self.assertIn("発言数ランキング（直近30日）", text)
        self.assertIn("発言花子", text)
        self.assertIn("250件", text)
        self.assertIn("発言次郎", text)
        self.assertIn("40件", text)
        self.assertNotIn("常連", text)
        self.assertNotIn("平均間隔", text)

    def test_empty_ranking_says_none(self) -> None:
        embed = build_ranking_embed([], 30)
        self.assertIn("ありません", embed_text(embed))


class AnnouncementsEmbedTests(unittest.TestCase):
    def test_lists_author_excerpt_reactions_and_link(self) -> None:
        embed = build_announcements_embed([make_announcement()], 999)
        text = embed_text(embed)
        self.assertIn("広報太郎", text)
        self.assertIn("合宿の告知です", text)
        self.assertIn("2026/12/26 00:17", text)
        self.assertIn("延べ5件", text)
        self.assertIn("リアクションした人数: 3人", text)
        self.assertIn("👍 3", text)
        self.assertIn("🎉 2", text)
        self.assertIn("https://discord.com/channels/999/222/333", text)

    def test_empty_announcements_says_none(self) -> None:
        embed = build_announcements_embed([], 999)
        self.assertIn("告知はありません", embed_text(embed))


class FakeResponse:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.deferred = False

    async def send_message(
        self, *, embed: discord.Embed | None = None, ephemeral: bool = False
    ) -> None:
        self.sent.append({"embed": embed, "ephemeral": ephemeral})

    async def defer(self, *, thinking: bool = False) -> None:
        self.deferred = True


class FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(
        self, *, embed: discord.Embed | None = None, ephemeral: bool = False
    ) -> None:
        self.sent.append({"embed": embed, "ephemeral": ephemeral})


class FakeInteraction:
    def __init__(self, user, guild_id: int | None = 999) -> None:
        self.user = user
        self.guild = None if guild_id is None else SimpleNamespace(id=guild_id)
        self.response = FakeResponse()
        self.followup = FakeFollowup()


class FakeAnalyticsDatabase:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple] = []
        self.summary = {
            "message_count": 120,
            "active_users": 9,
            "top_day": date(2026, 12, 20),
            "top_day_message_count": 30,
        }
        self.ranking = [
            {
                "user_id": 1,
                "display_name": "発言花子",
                "message_count": 250,
            }
        ]
        self.day_activity = {"message_count": 45, "active_users": 6}
        self.announcements = [make_announcement()]

    def _check(self, name: str, args: dict) -> None:
        self.calls.append((name, args))
        if self.fail:
            raise RuntimeError("database unavailable")

    async def fetch_period_summary(self, guild_id, start_date, end_date):
        self._check(
            "fetch_period_summary",
            {
                "guild_id": guild_id,
                "start_date": start_date,
                "end_date": end_date,
            },
        )
        return self.summary

    async def fetch_message_ranking(
        self, guild_id, start_date, end_date, *, limit=None
    ):
        self._check(
            "fetch_message_ranking",
            {
                "guild_id": guild_id,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
        )
        return self.ranking

    async def fetch_day_activity(self, guild_id, day):
        self._check("fetch_day_activity", {"guild_id": guild_id, "day": day})
        return self.day_activity

    async def fetch_announcements(
        self, guild_id, start_date, end_date, *, limit=None, order="newest"
    ):
        self._check(
            "fetch_announcements",
            {
                "guild_id": guild_id,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
                "order": order,
            },
        )
        return self.announcements

    async def fetch_announcements_for_day(self, guild_id, day):
        self._check(
            "fetch_announcements_for_day", {"guild_id": guild_id, "day": day}
        )
        return self.announcements

    def call_names(self) -> list[str]:
        return [name for name, _ in self.calls]


def make_member(*, admin: bool = False, role_ids: tuple[int, ...] = ()):
    return SimpleNamespace(
        guild_permissions=SimpleNamespace(administrator=admin),
        roles=[SimpleNamespace(id=role_id) for role_id in role_ids],
    )


def make_config(**overrides):
    values = {
        "activity_guild_id": 999,
        "activity_role_ids": (),
        "announce_channel_ids": (222,),
        "event_channel_ids": (),
        "english_channel_ids": (),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class ActivityCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.today_before = datetime.now(JST).date()

    def _commands(self, *, config=None, database=None):
        database = database or FakeAnalyticsDatabase()
        return ActivityCommands(config or make_config(), database), database

    async def test_summary_uses_period_and_does_not_count_regulars(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.summary.callback(commands, interaction)

        today = datetime.now(JST).date()
        self.assertIn(today, (self.today_before, datetime.now(JST).date()))
        self.assertTrue(interaction.response.deferred)
        self.assertEqual(database.call_names(), ["fetch_period_summary"])
        summary_call = database.calls[0][1]
        self.assertEqual(summary_call["guild_id"], 999)
        self.assertEqual(summary_call["end_date"], today)
        self.assertEqual(
            summary_call["start_date"], today - timedelta(days=29)
        )
        self.assertEqual(len(interaction.followup.sent), 1)
        reply = interaction.followup.sent[0]
        self.assertTrue(reply["ephemeral"])
        text = embed_text(reply["embed"])
        self.assertIn("120", text)
        self.assertIn("9", text)
        self.assertIn("2026-12-20", text)
        self.assertNotIn("常連", text)

    async def test_summary_accepts_custom_days(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.summary.callback(commands, interaction, days=7)

        summary_call = database.calls[0][1]
        self.assertEqual(
            summary_call["start_date"],
            summary_call["end_date"] - timedelta(days=6),
        )
        self.assertIn("直近7日", embed_text(interaction.followup.sent[0]["embed"]))

    async def test_summary_clamps_start_to_analytics_cutoff(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.summary.callback(commands, interaction, days=365)

        summary_call = database.calls[0][1]
        self.assertGreaterEqual(
            summary_call["start_date"], ANALYTICS_START_DATE
        )

    async def test_summary_rejects_days_out_of_range(self) -> None:
        for days in (0, 366, -1):
            with self.subTest(days=days):
                commands, database = self._commands()
                interaction = FakeInteraction(make_member(admin=True))

                await commands.summary.callback(commands, interaction, days=days)

                self.assertFalse(interaction.response.deferred)
                self.assertEqual(database.calls, [])
                self.assertEqual(len(interaction.response.sent), 1)
                reply = interaction.response.sent[0]
                self.assertTrue(reply["ephemeral"])
                self.assertEqual(reply["embed"].title, "エラー")

    async def test_day_parses_date_and_includes_announcements(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.day.callback(commands, interaction, date="2026-12-26")

        self.assertTrue(interaction.response.deferred)
        self.assertEqual(
            database.call_names(),
            ["fetch_day_activity", "fetch_announcements_for_day"],
        )
        self.assertEqual(database.calls[0][1]["day"], date(2026, 12, 26))
        self.assertEqual(database.calls[1][1]["day"], date(2026, 12, 26))
        reply = interaction.followup.sent[0]
        self.assertTrue(reply["ephemeral"])
        text = embed_text(reply["embed"])
        self.assertIn("45", text)
        self.assertIn("6", text)
        self.assertIn("広報太郎", text)
        self.assertIn("合宿の告知です", text)
        self.assertIn("https://discord.com/channels/999/222/333", text)

    async def test_day_rejects_invalid_date(self) -> None:
        for value in ("2026/12/26", "2026-02-30", "not-a-date", ""):
            with self.subTest(value=value):
                commands, database = self._commands()
                interaction = FakeInteraction(make_member(admin=True))

                await commands.day.callback(commands, interaction, date=value)

                self.assertFalse(interaction.response.deferred)
                self.assertEqual(database.calls, [])
                reply = interaction.response.sent[0]
                self.assertTrue(reply["ephemeral"])
                self.assertEqual(reply["embed"].title, "エラー")

    async def test_day_treats_announcements_as_empty_when_channel_unset(
        self,
    ) -> None:
        commands, database = self._commands(
            config=make_config(announce_channel_ids=())
        )
        interaction = FakeInteraction(make_member(admin=True))

        await commands.day.callback(commands, interaction, date="2026-12-26")

        self.assertEqual(database.call_names(), ["fetch_day_activity"])
        text = embed_text(interaction.followup.sent[0]["embed"])
        self.assertIn("告知はありません", text)

    async def test_ranking_uses_days_limit_and_lists_by_message_count(
        self,
    ) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.ranking.callback(commands, interaction)

        self.assertEqual(database.call_names(), ["fetch_message_ranking"])
        call = database.calls[0][1]
        self.assertEqual(call["limit"], 10)
        today = call["end_date"]
        self.assertEqual(call["start_date"], today - timedelta(days=29))
        self.assertIn(today, (self.today_before, datetime.now(JST).date()))
        reply = interaction.followup.sent[0]
        self.assertTrue(reply["ephemeral"])
        text = embed_text(reply["embed"])
        self.assertIn("発言花子", text)
        self.assertIn("250件", text)
        self.assertNotIn("常連", text)

    async def test_ranking_custom_days_and_limit_validation(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.ranking.callback(
            commands, interaction, days=7, limit=25
        )

        call = database.calls[0][1]
        self.assertEqual(call["limit"], 25)
        self.assertEqual(
            call["start_date"],
            max(
                call["end_date"] - timedelta(days=6),
                ANALYTICS_START_DATE,
            ),
        )
        for days, limit in ((0, 10), (366, 10), (30, 0), (30, 26)):
            with self.subTest(days=days, limit=limit):
                commands, database = self._commands()
                interaction = FakeInteraction(make_member(admin=True))

                await commands.ranking.callback(
                    commands, interaction, days=days, limit=limit
                )

                self.assertFalse(interaction.response.deferred)
                self.assertEqual(database.calls, [])
                self.assertEqual(
                    interaction.response.sent[0]["embed"].title, "エラー"
                )

    async def test_announcements_requires_configured_channel(self) -> None:
        commands, database = self._commands(
            config=make_config(announce_channel_ids=())
        )
        interaction = FakeInteraction(make_member(admin=True))

        await commands.announcements.callback(commands, interaction)

        self.assertFalse(interaction.response.deferred)
        self.assertEqual(database.calls, [])
        reply = interaction.response.sent[0]
        self.assertTrue(reply["ephemeral"])
        self.assertEqual(reply["embed"].title, "エラー")
        self.assertIn("RGA_ANNOUNCE_CHANNEL_IDS", embed_text(reply["embed"]))

    async def test_announcements_passes_limit_and_lists_links(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True))

        await commands.announcements.callback(commands, interaction, limit=5)

        self.assertEqual(database.call_names(), ["fetch_announcements"])
        call = database.calls[0][1]
        self.assertEqual(call["guild_id"], 999)
        self.assertEqual(call["start_date"], ANALYTICS_START_DATE)
        self.assertIn(
            call["end_date"], (self.today_before, datetime.now(JST).date())
        )
        self.assertEqual(call["limit"], 5)
        self.assertEqual(call["order"], "newest")
        reply = interaction.followup.sent[0]
        self.assertTrue(reply["ephemeral"])
        text = embed_text(reply["embed"])
        self.assertIn("広報太郎", text)
        self.assertIn("合宿の告知です", text)
        self.assertIn("延べ5件", text)
        self.assertIn("リアクションした人数: 3人", text)
        self.assertIn("https://discord.com/channels/999/222/333", text)

    async def test_announcements_rejects_limit_out_of_range(self) -> None:
        for limit in (0, 26):
            with self.subTest(limit=limit):
                commands, database = self._commands()
                interaction = FakeInteraction(make_member(admin=True))

                await commands.announcements.callback(
                    commands, interaction, limit=limit
                )

                self.assertFalse(interaction.response.deferred)
                self.assertEqual(database.calls, [])
                self.assertEqual(
                    interaction.response.sent[0]["embed"].title, "エラー"
                )

    async def test_permission_denied_returns_ephemeral_error(self) -> None:
        commands, database = self._commands(
            config=make_config(activity_role_ids=(10, 20))
        )
        interaction = FakeInteraction(make_member(role_ids=(30,)))

        await commands.summary.callback(commands, interaction)

        self.assertFalse(interaction.response.deferred)
        self.assertEqual(database.calls, [])
        reply = interaction.response.sent[0]
        self.assertTrue(reply["ephemeral"])
        self.assertEqual(reply["embed"].title, "エラー")

    async def test_configured_role_grants_permission(self) -> None:
        commands, database = self._commands(
            config=make_config(activity_role_ids=(10, 20))
        )
        interaction = FakeInteraction(make_member(role_ids=(20,)))

        await commands.summary.callback(commands, interaction)

        self.assertTrue(interaction.response.deferred)
        self.assertEqual(len(database.calls), 1)
        self.assertTrue(interaction.followup.sent[0]["ephemeral"])

    async def test_non_member_user_gets_server_only_error(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(SimpleNamespace(id=1))

        await commands.summary.callback(commands, interaction)

        self.assertFalse(interaction.response.deferred)
        self.assertEqual(database.calls, [])
        self.assertEqual(interaction.response.sent[0]["embed"].title, "エラー")

    async def test_other_guild_is_rejected_for_all_commands(self) -> None:
        scenarios = [
            ("summary", {}),
            ("day", {"date": "2026-12-26"}),
            ("ranking", {}),
            ("announcements", {}),
        ]
        for command_name, kwargs in scenarios:
            with self.subTest(command=command_name):
                commands, database = self._commands()
                interaction = FakeInteraction(
                    make_member(admin=True), guild_id=111
                )

                callback = getattr(commands, command_name).callback
                await callback(commands, interaction, **kwargs)

                self.assertFalse(interaction.response.deferred)
                self.assertEqual(database.calls, [])
                self.assertEqual(
                    interaction.followup.sent, []
                )
                self.assertEqual(len(interaction.response.sent), 1)
                reply = interaction.response.sent[0]
                self.assertTrue(reply["ephemeral"])
                self.assertEqual(reply["embed"].title, "エラー")
                self.assertIn("分析対象サーバー", embed_text(reply["embed"]))

    async def test_dm_is_rejected(self) -> None:
        commands, database = self._commands()
        interaction = FakeInteraction(make_member(admin=True), guild_id=None)

        await commands.summary.callback(commands, interaction)

        self.assertFalse(interaction.response.deferred)
        self.assertEqual(database.calls, [])
        reply = interaction.response.sent[0]
        self.assertTrue(reply["ephemeral"])
        self.assertEqual(reply["embed"].title, "エラー")

    async def test_missing_target_guild_is_rejected(self) -> None:
        commands, database = self._commands(
            config=make_config(activity_guild_id=None)
        )
        interaction = FakeInteraction(make_member(admin=True))

        await commands.summary.callback(commands, interaction)

        self.assertFalse(interaction.response.deferred)
        self.assertEqual(database.calls, [])
        self.assertEqual(interaction.response.sent[0]["embed"].title, "エラー")

    async def test_database_error_returns_error_embed(self) -> None:
        scenarios = [
            ("summary", {}),
            ("day", {"date": "2026-12-26"}),
            ("ranking", {}),
            ("announcements", {}),
        ]
        for command_name, kwargs in scenarios:
            with self.subTest(command=command_name):
                database = FakeAnalyticsDatabase(fail=True)
                commands, _ = self._commands(database=database)
                interaction = FakeInteraction(make_member(admin=True))

                callback = getattr(commands, command_name).callback
                await callback(commands, interaction, **kwargs)

                self.assertTrue(interaction.response.deferred)
                self.assertEqual(len(interaction.followup.sent), 1)
                reply = interaction.followup.sent[0]
                self.assertTrue(reply["ephemeral"])
                self.assertEqual(reply["embed"].title, "エラー")
                self.assertEqual(
                    reply["embed"].description, "集計に失敗しました。"
                )


if __name__ == "__main__":
    unittest.main()
