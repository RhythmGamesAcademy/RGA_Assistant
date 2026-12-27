import os
import tempfile
import unittest
from datetime import time, timedelta
from unittest.mock import patch

from config import (
    DEFAULT_ACTIVITY_EXCLUDED_CHANNEL_IDS,
    load_config,
    load_env_files,
    parse_cancel_trigger,
    parse_category_ids,
    parse_channel_mappings,
    parse_discord_ids,
    parse_optional_id,
    parse_positive_float,
    parse_positive_int,
    parse_remind_time,
    parse_reminder_after,
    parse_reminder_targets,
    parse_trigger_texts,
    validate_mention_targets,
)


class ReminderIntervalConfigTests(unittest.TestCase):
    def test_supports_multiple_time_units(self) -> None:
        self.assertEqual(parse_reminder_after(30, "minutes"), timedelta(minutes=30))
        self.assertEqual(parse_reminder_after(2, "hours"), timedelta(hours=2))
        self.assertEqual(parse_reminder_after(2, "weeks"), timedelta(weeks=2))

    def test_unit_is_case_insensitive_and_defaults_to_days_elsewhere(self) -> None:
        self.assertEqual(parse_reminder_after(14, "DAYS"), timedelta(days=14))

    def test_rejects_unknown_units_and_nonpositive_intervals(self) -> None:
        with self.assertRaises(ValueError):
            parse_reminder_after(1, "months")
        with self.assertRaises(ValueError):
            parse_reminder_after(0, "days")


class CategoryIdConfigTests(unittest.TestCase):
    def test_parses_multiple_category_ids(self) -> None:
        self.assertEqual(parse_category_ids("10, 20,30"), (10, 20, 30))

    def test_removes_duplicate_category_ids(self) -> None:
        self.assertEqual(parse_category_ids("10,20,10"), (10, 20))

    def test_rejects_invalid_category_ids(self) -> None:
        for value in ("", "10,nope", "0", "-2"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_category_ids(value)


class ReminderTargetConfigTests(unittest.TestCase):
    def test_maps_target_names_to_delivery_targets(self) -> None:
        self.assertEqual(parse_reminder_targets("ticket"), ("ticket",))
        self.assertEqual(parse_reminder_targets("operations"), ("operations",))
        self.assertEqual(parse_reminder_targets("BOTH"), ("ticket", "operations"))

    def test_rejects_unknown_target(self) -> None:
        with self.assertRaises(ValueError):
            parse_reminder_targets("everywhere")


class MentionTargetConfigTests(unittest.TestCase):
    def test_accepts_role_only_user_only_or_neither(self) -> None:
        validate_mention_targets(123, None)
        validate_mention_targets(None, 456)
        validate_mention_targets(None, None)

    def test_rejects_setting_both_role_and_user(self) -> None:
        with self.assertRaises(ValueError):
            validate_mention_targets(123, 456)


class OptionalIdConfigTests(unittest.TestCase):
    def test_parses_present_and_absent_ids(self) -> None:
        self.assertEqual(parse_optional_id("123", "RGA_X"), 123)
        self.assertIsNone(parse_optional_id("", "RGA_X"))

    def test_rejects_invalid_ids(self) -> None:
        for value in ("abc", "0", "-1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_optional_id(value, "RGA_X")


class RetryConfigTests(unittest.TestCase):
    def test_parses_positive_values(self) -> None:
        self.assertEqual(parse_positive_float("60", "RGA_X"), 60.0)
        self.assertEqual(parse_positive_int("6", "RGA_X"), 6)

    def test_rejects_nonpositive_or_invalid_values(self) -> None:
        for value in ("0", "-5", "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_positive_float(value, "RGA_X")
        for value in ("0", "-5", "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_positive_int(value, "RGA_X")


class ReminderTriggerConfigTests(unittest.TestCase):
    def test_parses_comma_separated_keywords(self) -> None:
        self.assertEqual(
            parse_trigger_texts("終了, End"),
            ("終了", "End"),
        )

    def test_single_keyword_stays_a_one_tuple(self) -> None:
        self.assertEqual(parse_trigger_texts("End"), ("End",))

    def test_removes_duplicates_and_blank_entries(self) -> None:
        self.assertEqual(parse_trigger_texts("End, , End , 終了"), ("End", "終了"))

    def test_rejects_empty_value(self) -> None:
        for value in ("", "  ", ",", " , "):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_trigger_texts(value)


class CancelTriggerConfigTests(unittest.TestCase):
    def test_accepts_known_trigger_names(self) -> None:
        self.assertEqual(parse_cancel_trigger("image"), "image")
        self.assertEqual(parse_cancel_trigger("keyword"), "keyword")

    def test_normalizes_case_and_whitespace(self) -> None:
        self.assertEqual(parse_cancel_trigger(" Image "), "image")
        self.assertEqual(parse_cancel_trigger("KEYWORD"), "keyword")

    def test_rejects_unknown_trigger_names(self) -> None:
        for value in ("", "text", "both", "image,keyword"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_cancel_trigger(value)


class ExcludedChannelConfigTests(unittest.TestCase):
    def test_parses_optional_excluded_channel_ids(self) -> None:
        self.assertEqual(
            parse_discord_ids("100, 200", "RGA_EXCLUDED_CHANNEL_IDS", allow_empty=True),
            (100, 200),
        )
        self.assertEqual(
            parse_discord_ids("", "RGA_EXCLUDED_CHANNEL_IDS", allow_empty=True),
            (),
        )

    def test_rejects_invalid_excluded_channel_ids(self) -> None:
        with self.assertRaises(ValueError):
            parse_discord_ids("100,nope", "RGA_EXCLUDED_CHANNEL_IDS", allow_empty=True)


class ChannelMappingConfigTests(unittest.TestCase):
    def test_parses_category_channel_pairs_in_order(self) -> None:
        self.assertEqual(
            parse_channel_mappings(
                " 111: 222 , 333:444", "RGA_APPLICATION_NOTIFY_CHANNELS"
            ),
            ((111, 222), (333, 444)),
        )

    def test_empty_value_means_no_overrides(self) -> None:
        self.assertEqual(parse_channel_mappings("", "RGA_X"), ())

    def test_rejects_invalid_pairs_and_duplicate_categories(self) -> None:
        for value in (
            "111222",
            "111:",
            ":222",
            "111:222:333",
            "0:222",
            "111:-2",
            "111:222, 111:333",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_channel_mappings(value, "RGA_X")

    def test_channel_ids_may_repeat_across_categories(self) -> None:
        self.assertEqual(
            parse_channel_mappings("111:999, 222:999", "RGA_X"),
            ((111, 999), (222, 999)),
        )


class RemindTimeConfigTests(unittest.TestCase):
    def test_parses_hhmm(self) -> None:
        self.assertEqual(
            parse_remind_time(" 19:00 ", "RGA_TODO_REMIND_TIME"),
            time(19, 0),
        )
        self.assertEqual(
            parse_remind_time("09:30", "RGA_TODO_REMIND_TIME"),
            time(9, 30),
        )

    def test_rejects_invalid_times(self) -> None:
        for value in ("", "abc", "19", "19:00:30", "24:00", "19:5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_remind_time(value, "RGA_TODO_REMIND_TIME")


class MeetingLogRoleIdsConfigTests(unittest.TestCase):
    def test_meeting_log_role_ids_parse_and_dedupe(self) -> None:
        self.assertEqual(parse_discord_ids("10,20,10", "RGA_MEETING_LOG_ROLE_IDS", allow_empty=True), (10, 20))

    def test_meeting_log_role_ids_allow_empty(self) -> None:
        self.assertEqual(parse_discord_ids("", "RGA_MEETING_LOG_ROLE_IDS", allow_empty=True), ())


MEETING_LOG_ENV_VARS = (
    "DISCORD_TOKEN",
    "RGA_DATABASE_URL",
    "RGA_GEMINI_API_KEY",
    "RGA_GEMINI_MODEL",
    "RGA_MEETING_LOG_ROLE_IDS",
    "RGA_MEETING_LOG_WINDOW_HOURS",
    "RGA_MEETING_LOG_AUTO_SOURCE",
    "RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID",
    "RGA_MEETING_LOG_INTERVAL_HOURS",
)


class MeetingLogLoadConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {name: os.environ.get(name) for name in MEETING_LOG_ENV_VARS}
        for name in MEETING_LOG_ENV_VARS:
            os.environ.pop(name, None)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _load(self, **values):
        for name, value in values.items():
            os.environ[name] = value
        with patch.dict(
            os.environ,
            {
                "DISCORD_TOKEN": "token",
                "RGA_DATABASE_URL": "postgresql://u:p@localhost/db",
                "RGA_TICKET_CATEGORY_IDS": "10",
            },
        ), patch("config.load_env_files"):
            return load_config()

    def test_gemini_api_key_unset_is_none(self) -> None:
        self.assertIsNone(self._load().gemini_api_key)

    def test_gemini_api_key_set_is_kept(self) -> None:
        config = self._load(RGA_GEMINI_API_KEY=" gemini-key ")
        self.assertEqual(config.gemini_api_key, "gemini-key")

    def test_gemini_model_defaults_to_gemini_flash(self) -> None:
        self.assertEqual(self._load().gemini_model, "gemini-2.5-flash")

    def test_gemini_model_custom_value(self) -> None:
        self.assertEqual(self._load(RGA_GEMINI_MODEL="gemini-2.5-pro").gemini_model, "gemini-2.5-pro")

    def test_gemini_model_rejects_empty(self) -> None:
        with self.assertRaises(ValueError):
            self._load(RGA_GEMINI_MODEL=" ")

    def test_meeting_log_role_ids_default_empty(self) -> None:
        self.assertEqual(self._load().meeting_log_role_ids, ())

    def test_meeting_log_role_ids_parsed(self) -> None:
        self.assertEqual(
            self._load(RGA_MEETING_LOG_ROLE_IDS="10, 20,10").meeting_log_role_ids,
            (10, 20),
        )

    def test_meeting_log_window_defaults_to_72_hours(self) -> None:
        self.assertEqual(self._load().meeting_log_window, timedelta(hours=72))

    def test_meeting_log_window_custom_hours(self) -> None:
        self.assertEqual(
            self._load(RGA_MEETING_LOG_WINDOW_HOURS="48").meeting_log_window,
            timedelta(hours=48),
        )

    def test_meeting_log_window_rejects_invalid_values(self) -> None:
        for value in ("", "abc", "0", "-1", "1.5"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self._load(RGA_MEETING_LOG_WINDOW_HOURS=value)

    def test_meeting_log_auto_source_defaults_to_empty(self) -> None:
        self.assertEqual(self._load().meeting_log_auto_source_channels, ())

    def test_meeting_log_auto_source_parsed_and_deduped(self) -> None:
        self.assertEqual(
            self._load(RGA_MEETING_LOG_AUTO_SOURCE="10, 20,10").meeting_log_auto_source_channels,
            (10, 20),
        )

    def test_meeting_log_auto_post_channel_defaults_to_none(self) -> None:
        self.assertIsNone(self._load().meeting_log_auto_post_channel_id)

    def test_meeting_log_auto_post_channel_parsed(self) -> None:
        self.assertEqual(
            self._load(RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID=" 555 ").meeting_log_auto_post_channel_id,
            555,
        )

    def test_meeting_log_auto_post_channel_rejects_invalid(self) -> None:
        for value in ("abc", "0", "-1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self._load(RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID=value)

    def test_meeting_log_interval_defaults_to_72_hours(self) -> None:
        self.assertEqual(self._load().meeting_log_interval, timedelta(hours=72))

    def test_meeting_log_interval_custom_hours(self) -> None:
        self.assertEqual(
            self._load(RGA_MEETING_LOG_INTERVAL_HOURS="48").meeting_log_interval,
            timedelta(hours=48),
        )

    def test_meeting_log_interval_rejects_invalid_values(self) -> None:
        for value in ("", "abc", "0", "-1", "1.5"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self._load(RGA_MEETING_LOG_INTERVAL_HOURS=value)


ANALYTICS_ENV_VARS = (
    "RGA_ANALYTICS_DATABASE_URL",
    "RGA_ACTIVITY_GUILD_ID",
    "RGA_ANNOUNCE_CHANNEL_IDS",
    "RGA_ANNOUNCE_CHANNEL_ID",
    "RGA_EVENT_CHANNEL_IDS",
    "RGA_ENGLISH_CHANNEL_IDS",
    "RGA_ACTIVITY_ROLE_IDS",
    "RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS",
    "RGA_ACTIVITY_EXCLUDED_CHANNEL_PREFIXES",
)


class ActivityAnalyticsConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {name: os.environ.get(name) for name in ANALYTICS_ENV_VARS}
        for name in ANALYTICS_ENV_VARS:
            os.environ.pop(name, None)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _load(self, **values):
        env = {
            "DISCORD_TOKEN": "token",
            "RGA_DATABASE_URL": "postgresql://u:p@localhost/db",
            "RGA_TICKET_CATEGORY_IDS": "10",
        }
        env.update(values)
        with patch.dict(os.environ, env), patch("config.load_env_files"):
            return load_config()

    def test_analytics_settings_default_off(self) -> None:
        config = self._load()
        self.assertIsNone(config.analytics_database_url)
        self.assertIsNone(config.activity_guild_id)
        self.assertEqual(config.announce_channel_ids, ())
        self.assertEqual(config.event_channel_ids, ())
        self.assertEqual(config.english_channel_ids, ())
        self.assertEqual(config.activity_role_ids, ())
        self.assertEqual(
            config.activity_excluded_channel_ids,
            DEFAULT_ACTIVITY_EXCLUDED_CHANNEL_IDS,
        )
        self.assertEqual(
            config.activity_excluded_channel_prefixes,
            ("ticket-", "closed-"),
        )

    def test_analytics_database_url_requires_activity_guild_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "RGA_ACTIVITY_GUILD_ID"):
            self._load(RGA_ANALYTICS_DATABASE_URL="postgresql://example.invalid/analytics")

    def test_analytics_settings_are_loaded(self) -> None:
        config = self._load(
            RGA_ANALYTICS_DATABASE_URL=" postgresql://example.invalid/analytics ",
            RGA_ACTIVITY_GUILD_ID=" 123 ",
            RGA_ANNOUNCE_CHANNEL_IDS="456,457",
            RGA_EVENT_CHANNEL_IDS="458,459",
            RGA_ENGLISH_CHANNEL_IDS="457,459",
            RGA_ACTIVITY_ROLE_IDS="10,20,10",
            RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS="30,40",
            RGA_ACTIVITY_EXCLUDED_CHANNEL_PREFIXES=" Ticket- , custom-, ticket- ",
        )
        self.assertEqual(
            config.analytics_database_url,
            "postgresql://example.invalid/analytics",
        )
        self.assertEqual(config.activity_guild_id, 123)
        self.assertEqual(config.announce_channel_ids, (456, 457))
        self.assertEqual(config.event_channel_ids, (458, 459))
        self.assertEqual(config.english_channel_ids, (457, 459))
        self.assertEqual(config.activity_role_ids, (10, 20))
        self.assertEqual(
            config.activity_excluded_channel_ids,
            (*DEFAULT_ACTIVITY_EXCLUDED_CHANNEL_IDS, 30, 40),
        )
        self.assertEqual(
            config.activity_excluded_channel_prefixes,
            ("Ticket-", "custom-"),
        )

    def test_activity_excluded_channel_prefixes_can_be_disabled(self) -> None:
        config = self._load(RGA_ACTIVITY_EXCLUDED_CHANNEL_PREFIXES=" ")
        self.assertEqual(config.activity_excluded_channel_prefixes, ())

    def test_legacy_announce_channel_id_is_still_read(self) -> None:
        config = self._load(RGA_ANNOUNCE_CHANNEL_ID="456")
        self.assertEqual(config.announce_channel_ids, (456,))

    def test_announce_and_event_channels_must_not_overlap(self) -> None:
        with self.assertRaisesRegex(ValueError, "must not contain the same"):
            self._load(
                RGA_ANNOUNCE_CHANNEL_IDS="456",
                RGA_EVENT_CHANNEL_IDS="456",
            )


SPLIT_ENV_VARS = ("DISCORD_TOKEN", "RGA_REMINDER_VALUE")


class LoadEnvFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {name: os.environ.get(name) for name in SPLIT_ENV_VARS}
        for name in SPLIT_ENV_VARS:
            os.environ.pop(name, None)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_setting_file_wins_over_env_file_for_duplicated_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            setting_path = os.path.join(directory, ".setting")
            env_path = os.path.join(directory, ".env")
            with open(setting_path, "w", encoding="utf-8") as file:
                file.write("RGA_REMINDER_VALUE=7\n")
            with open(env_path, "w", encoding="utf-8") as file:
                file.write("RGA_REMINDER_VALUE=14\nDISCORD_TOKEN=bot-token\n")

            load_env_files(setting_path, env_path)

            self.assertEqual(os.environ["RGA_REMINDER_VALUE"], "7")
            self.assertEqual(os.environ["DISCORD_TOKEN"], "bot-token")

    def test_process_environment_outranks_both_files(self) -> None:
        os.environ["RGA_REMINDER_VALUE"] = "3"
        with tempfile.TemporaryDirectory() as directory:
            setting_path = os.path.join(directory, ".setting")
            env_path = os.path.join(directory, ".env")
            with open(setting_path, "w", encoding="utf-8") as file:
                file.write("RGA_REMINDER_VALUE=7\n")
            with open(env_path, "w", encoding="utf-8") as file:
                file.write("RGA_REMINDER_VALUE=14\n")

            load_env_files(setting_path, env_path)

            self.assertEqual(os.environ["RGA_REMINDER_VALUE"], "3")

    def test_missing_files_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            load_env_files(
                os.path.join(directory, "absent-setting"),
                os.path.join(directory, "absent-env"),
            )

            self.assertEqual(os.environ.get("DISCORD_TOKEN"), None)
            self.assertEqual(os.environ.get("RGA_REMINDER_VALUE"), None)


if __name__ == "__main__":
    unittest.main()
