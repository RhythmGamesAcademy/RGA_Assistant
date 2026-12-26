import unittest
from datetime import date, datetime, timedelta, timezone

import discord

from analytics import (
    EXCERPT_MAX_LENGTH,
    JST,
    REGULAR_MIN_ACTIVE_DAYS,
    REGULAR_WINDOW_DAYS,
    average_interval_days,
    emoji_key,
    has_activity_permission,
    is_normal_message_type,
    make_excerpt,
    parse_jst_date,
    to_jst_date,
)


class AnalyticsHelperTests(unittest.TestCase):
    def test_constants_match_specification(self) -> None:
        self.assertEqual(JST.utcoffset(None), timedelta(hours=9))
        self.assertEqual(REGULAR_WINDOW_DAYS, 30)
        self.assertEqual(REGULAR_MIN_ACTIVE_DAYS, 10)
        self.assertEqual(EXCERPT_MAX_LENGTH, 120)

    def test_to_jst_date_uses_jst_day_boundary(self) -> None:
        self.assertEqual(
            to_jst_date(datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)),
            date(2026, 12, 26),
        )
        self.assertEqual(
            to_jst_date(datetime(2026, 12, 25, 14, 59, tzinfo=timezone.utc)),
            date(2026, 12, 25),
        )

    def test_parse_jst_date_accepts_iso_date_and_rejects_invalid(self) -> None:
        self.assertEqual(parse_jst_date("2026-12-26"), date(2026, 12, 26))
        for value in ("", "2026/12/26", "not-a-date", "2026-02-30"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_jst_date(value)

    def test_make_excerpt_uses_first_non_empty_line(self) -> None:
        self.assertEqual(make_excerpt("  1行目  \n\n2行目"), "1行目")
        self.assertEqual(make_excerpt(""), "")
        self.assertEqual(make_excerpt(" \n\t\n "), "")
        self.assertEqual(make_excerpt("a   b\tc"), "a b c")

    def test_make_excerpt_truncates_to_limit_with_ellipsis(self) -> None:
        self.assertEqual(make_excerpt("a" * 120), "a" * 120)
        excerpt = make_excerpt("あ" * 121)
        self.assertEqual(len(excerpt), 120)
        self.assertEqual(excerpt, "あ" * 119 + "…")

    def test_average_interval_days_rounds_to_one_decimal(self) -> None:
        self.assertEqual(average_interval_days(28), 1.1)
        self.assertEqual(average_interval_days(24), 1.3)
        self.assertEqual(average_interval_days(10), 3.0)
        self.assertIsNone(average_interval_days(0))

    def test_emoji_key_handles_unicode_and_custom_emoji(self) -> None:
        self.assertEqual(emoji_key("👍"), "👍")
        self.assertEqual(
            emoji_key(discord.PartialEmoji(name="x", id=123)),
            "x:123",
        )
        self.assertEqual(emoji_key(discord.PartialEmoji(name="👍")), "👍")

    def test_is_normal_message_type_allows_only_normal_types(self) -> None:
        for message_type in (
            discord.MessageType.default,
            discord.MessageType.reply,
            discord.MessageType.thread_starter_message,
        ):
            with self.subTest(message_type=message_type):
                self.assertTrue(is_normal_message_type(message_type))
        for message_type in (
            discord.MessageType.pins_add,
            discord.MessageType.new_member,
        ):
            with self.subTest(message_type=message_type):
                self.assertFalse(is_normal_message_type(message_type))

    def test_has_activity_permission(self) -> None:
        self.assertTrue(has_activity_permission(True, set(), ()))
        self.assertTrue(has_activity_permission(True, set(), (1, 2)))
        self.assertTrue(has_activity_permission(False, {2, 3}, (2, 4)))
        self.assertFalse(has_activity_permission(False, {3}, (2, 4)))
        self.assertFalse(has_activity_permission(False, {2}, ()))
        self.assertFalse(has_activity_permission(False, set(), ()))


if __name__ == "__main__":
    unittest.main()
