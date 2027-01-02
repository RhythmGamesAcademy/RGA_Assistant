import os
import tempfile
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from config import (
    SettingsReloader,
    build_config,
    read_env_file_values,
)
from main import RGAAssistant


class SettingsReloadTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.env_path = os.path.join(self._tmp.name, ".env")
        self.setting_path = os.path.join(self._tmp.name, ".setting")

    def _write(self, path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)

    def make_reloader(
        self,
        *,
        setting_text: str,
        env_text: str | None = None,
        process_env: dict[str, str] | None = None,
    ) -> tuple:
        if env_text is None:
            env_text = (
                "DISCORD_TOKEN=token\n"
                "RGA_DATABASE_URL=postgresql://u:p@localhost/rga\n"
            )
        self._write(self.env_path, env_text)
        self._write(self.setting_path, setting_text)
        env_values = read_env_file_values(self.env_path)
        setting_values = read_env_file_values(self.setting_path)
        effective = dict(env_values)
        effective.update(setting_values)
        effective.update(process_env or {})
        initial = build_config(effective)
        reloader = SettingsReloader(
            initial,
            setting_file=self.setting_path,
            env_file_values=env_values,
            process_env=process_env or {},
            initial_setting_text=setting_text,
        )
        return initial, reloader


class SettingsReloaderTests(SettingsReloadTestBase):
    def test_reloads_changed_setting_and_ignores_unchanged_file(self) -> None:
        _, reloader = self.make_reloader(
            setting_text=(
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_REMINDER_VALUE=14\n"
            )
        )
        self.assertIsNone(reloader.check_and_reload())

        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=20\n"
                "RGA_REMINDER_VALUE=30\n"
                "RGA_OPERATIONS_CHANNEL_ID=555\n"
            ),
        )
        result = reloader.check_and_reload()

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.config.ticket_category_ids, (20,))
        self.assertEqual(result.config.reminder_after, timedelta(days=30))
        self.assertEqual(result.config.operations_channel_id, 555)
        self.assertIn("ticket_category_ids", result.changed_fields)
        self.assertIn("reminder_after", result.changed_fields)
        self.assertEqual(result.restart_required_fields, ())
        # The active config changes only when the caller applies the result.
        self.assertEqual(reloader.config.ticket_category_ids, (10,))
        reloader.apply(result.config)
        self.assertEqual(reloader.config.ticket_category_ids, (20,))
        self.assertEqual(reloader.config.operations_channel_id, 555)
        self.assertIsNone(reloader.check_and_reload())

    def test_preserves_process_and_env_file_precedence(self) -> None:
        _, reloader = self.make_reloader(
            setting_text="RGA_TICKET_CATEGORY_IDS=10\n",
            env_text=(
                "DISCORD_TOKEN=token\n"
                "RGA_DATABASE_URL=postgresql://u:p@localhost/rga\n"
                "RGA_TICKET_CATEGORY_IDS=99\n"
                "RGA_REMINDER_VALUE=5\n"
            ),
            process_env={"RGA_REMINDER_VALUE": "3"},
        )
        self.assertEqual(reloader.config.ticket_category_ids, (10,))
        self.assertEqual(reloader.config.reminder_after, timedelta(days=3))

        self._write(
            self.setting_path,
            "RGA_TICKET_CATEGORY_IDS=20\nRGA_REMINDER_VALUE=7\n",
        )
        result = reloader.check_and_reload()
        assert result is not None
        self.assertEqual(result.config.ticket_category_ids, (20,))
        self.assertEqual(result.config.reminder_after, timedelta(days=3))

        # Removing a key from .setting falls back to the .env snapshot.
        self._write(self.setting_path, "RGA_REMINDER_VALUE=7\n")
        result = reloader.check_and_reload()
        assert result is not None
        self.assertEqual(result.config.ticket_category_ids, (99,))
        self.assertEqual(result.config.reminder_after, timedelta(days=3))

    def test_startup_only_fields_keep_old_values_and_are_reported(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text=(
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_WEBHOOK_PORT=8080\n"
                "RGA_GEMINI_MODEL=gemini-old\n"
            )
        )
        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_WEBHOOK_PORT=9090\n"
                "RGA_DATABASE_URL=postgresql://changed/rga\n"
                "RGA_GEMINI_API_KEY=new-key\n"
                "RGA_GEMINI_MODEL=gemini-new\n"
                "RGA_ACTIVITY_GUILD_ID=999\n"
            ),
        )
        result = reloader.check_and_reload()
        assert result is not None
        self.assertEqual(result.config.todo_webhook_port, 8080)
        self.assertEqual(result.config.database_url, initial.database_url)
        self.assertIsNone(result.config.gemini_api_key)
        self.assertEqual(result.config.gemini_model, "gemini-new")
        self.assertIsNone(result.config.activity_guild_id)
        self.assertEqual(
            set(result.restart_required_fields),
            {
                "activity_guild_id",
                "database_url",
                "gemini_api_key",
                "todo_webhook_port",
            },
        )
        self.assertIn("gemini_model", result.changed_fields)
        self.assertNotIn("todo_webhook_port", result.changed_fields)

    def test_locked_fields_are_kept_and_reported(self) -> None:
        _, reloader = self.make_reloader(
            setting_text=(
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=100\n"
                "RGA_WEBHOOK_PORT=8080\n"
            )
        )
        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=200\n"
                "RGA_WEBHOOK_PORT=8080\n"
            ),
        )
        result = reloader.check_and_reload(["github_notify_channel_id"])
        assert result is not None
        self.assertEqual(result.config.github_notify_channel_id, 100)
        self.assertEqual(result.restart_required_fields, ("github_notify_channel_id",))
        self.assertEqual(result.changed_fields, ())

        with self.assertRaises(ValueError):
            reloader.check_and_reload(["not_a_config_field"])

    def test_invalid_setting_raises_and_keeps_current_config(self) -> None:
        _, reloader = self.make_reloader(
            setting_text="RGA_TICKET_CATEGORY_IDS=10\n"
        )
        self._write(
            self.setting_path,
            "RGA_TICKET_CATEGORY_IDS=10\nRGA_MEETING_LOG_AUTO_CRON=bad\n",
        )
        with self.assertRaises(ValueError):
            reloader.check_and_reload()
        self.assertEqual(
            reloader.config.meeting_log_cron.expression, "0 19 */3 * *"
        )
        # The invalid content is remembered so the watcher does not log it
        # every tick; fixing the file triggers a new attempt.
        self.assertIsNone(reloader.check_and_reload())

        self._write(
            self.setting_path,
            "RGA_TICKET_CATEGORY_IDS=10\n"
            "RGA_MEETING_LOG_AUTO_CRON=30 8 * * 1\n",
        )
        result = reloader.check_and_reload()
        assert result is not None
        self.assertEqual(result.config.meeting_log_cron.expression, "30 8 * * 1")


class RGAAssistantConfigReloadTests(SettingsReloadTestBase):
    def test_reload_updates_shared_config_and_runtime_components(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text=(
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_REMINDER_VALUE=14\n"
                "RGA_RETRY_BASE_SECONDS=60\n"
                "RGA_GEMINI_MODEL=gemini-old\n"
                "RGA_WEBHOOK_PORT=8080\n"
            ),
            env_text=(
                "DISCORD_TOKEN=token\n"
                "RGA_DATABASE_URL=postgresql://u:p@localhost/rga\n"
                "RGA_GEMINI_API_KEY=gemini-key\n"
            ),
        )
        client = RGAAssistant(initial, config_reloader=reloader)
        client.database = SimpleNamespace(
            reminder_after=initial.reminder_after,
            targets=initial.reminder_targets,
            retry_base_seconds=initial.retry_base_seconds,
            retry_max_seconds=initial.retry_max_seconds,
            retry_max_attempts=initial.retry_max_attempts,
        )
        client.todo_database = SimpleNamespace(
            retry_base_seconds=initial.retry_base_seconds,
            retry_max_seconds=initial.retry_max_seconds,
            retry_max_attempts=initial.retry_max_attempts,
        )
        client.meeting_client = MagicMock()
        client.meeting_log_database = object()

        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_REMINDER_VALUE=30\n"
                "RGA_RETRY_BASE_SECONDS=15\n"
                "RGA_GEMINI_MODEL=gemini-new\n"
                "RGA_WEBHOOK_PORT=9090\n"
            ),
        )
        with self.assertLogs("rga_assistant", level="INFO") as logs:
            changed = client.reload_config_if_changed()

        self.assertTrue(changed)
        self.assertEqual(client.config.reminder_after, timedelta(days=30))
        self.assertEqual(client.database.reminder_after, timedelta(days=30))
        self.assertEqual(client.database.retry_base_seconds, 15.0)
        self.assertEqual(client.todo_database.retry_base_seconds, 15.0)
        self.assertEqual(client.config.todo_webhook_port, 8080)
        client.meeting_client.update_config.assert_called_once_with(
            api_key="gemini-key", model="gemini-new"
        )
        output = "\n".join(logs.output)
        self.assertIn("Reloaded .setting", output)
        self.assertIn("todo_webhook_port", output)
        self.assertNotIn("9090", output)
        self.assertNotIn("gemini-key", output)

    def test_invalid_reload_is_logged_and_keeps_old_config(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text="RGA_TICKET_CATEGORY_IDS=10\n"
        )
        client = RGAAssistant(initial, config_reloader=reloader)
        self._write(
            self.setting_path,
            "RGA_TICKET_CATEGORY_IDS=10\nRGA_WEBHOOK_PORT=not-a-number\n",
        )
        with self.assertLogs("rga_assistant", level="ERROR") as logs:
            changed = client.reload_config_if_changed()
        self.assertFalse(changed)
        self.assertIsNone(client.config.todo_webhook_port)
        self.assertIn("Failed to reload .setting", "\n".join(logs.output))

    def test_github_fields_need_restart_when_handler_was_not_started(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text="RGA_TICKET_CATEGORY_IDS=10\n"
        )
        client = RGAAssistant(initial, config_reloader=reloader)
        self.assertIsNone(client.github_webhook)
        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_WEBHOOK_PORT=8080\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=123\n"
            ),
        )
        with self.assertLogs("rga_assistant", level="WARNING") as logs:
            changed = client.reload_config_if_changed()
        self.assertFalse(changed)
        self.assertIsNone(client.config.github_notify_channel_id)
        self.assertIsNone(client.config.todo_webhook_port)
        output = "\n".join(logs.output)
        self.assertIn("github_notify_channel_id", output)
        self.assertIn("todo_webhook_port", output)

    def test_disabled_feature_settings_require_restart(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text="RGA_TICKET_CATEGORY_IDS=10\n"
        )
        client = RGAAssistant(initial, config_reloader=reloader)
        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_TODO_ROLE_IDS=44\n"
                "RGA_TODO_WEBHOOK_SECRET=relay-secret\n"
                "RGA_MEETING_LOG_AUTO_CRON=30 8 * * 1\n"
                "RGA_MEETING_LOG_ROLE_IDS=55\n"
                "RGA_ANNOUNCE_CHANNEL_ID=300\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=123\n"
                "RGA_WEBHOOK_PORT=8080\n"
            ),
        )
        with self.assertLogs("rga_assistant", level="WARNING") as logs:
            changed = client.reload_config_if_changed()

        self.assertFalse(changed)
        self.assertEqual(client.config.todo_role_ids, ())
        self.assertIsNone(client.config.todo_webhook_secret)
        self.assertEqual(
            client.config.meeting_log_cron.expression, "0 19 */3 * *"
        )
        self.assertEqual(client.config.meeting_log_role_ids, ())
        self.assertIsNone(client.config.announce_channel_id)
        self.assertIsNone(client.config.github_notify_channel_id)
        self.assertIsNone(client.config.todo_webhook_port)
        output = "\n".join(logs.output)
        for name in (
            "github_notify_channel_id",
            "todo_role_ids",
            "todo_webhook_secret",
            "meeting_log_cron",
            "meeting_log_role_ids",
            "announce_channel_id",
            "todo_webhook_port",
        ):
            self.assertIn(name, output)
        self.assertNotIn("relay-secret", output)

    def test_reload_applies_active_feature_runtime_settings(self) -> None:
        initial, reloader = self.make_reloader(
            setting_text=(
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_ACTIVITY_GUILD_ID=1\n"
                "RGA_WEBHOOK_PORT=8080\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=100\n"
            ),
            env_text=(
                "DISCORD_TOKEN=token\n"
                "RGA_DATABASE_URL=postgresql://u:p@localhost/rga\n"
                "RGA_ANALYTICS_DATABASE_URL=postgresql://u:p@localhost/analytics\n"
                "RGA_TODO_BASE_URL=https://todo.example\n"
                "RGA_TODO_LIST_TOKEN=todo-token\n"
                "RGA_GEMINI_API_KEY=gemini-key\n"
            ),
        )
        client = RGAAssistant(initial, config_reloader=reloader)
        client.github_webhook = object()
        client.todo_client = MagicMock()
        client._webhook_runner = object()
        client.meeting_client = MagicMock()
        client.meeting_log_database = object()
        client.analytics_database = object()
        client.analytics_tracker = object()

        self._write(
            self.setting_path,
            (
                "RGA_TICKET_CATEGORY_IDS=10\n"
                "RGA_ACTIVITY_GUILD_ID=1\n"
                "RGA_WEBHOOK_PORT=8080\n"
                "RGA_GITHUB_NOTIFY_CHANNEL_ID=123\n"
                "RGA_TODO_ROLE_IDS=44\n"
                "RGA_TODO_REMIND_CHANNEL_ID=333\n"
                "RGA_TODO_WEBHOOK_SECRET=relay-secret\n"
                "RGA_MEETING_LOG_ROLE_IDS=55\n"
                "RGA_MEETING_LOG_AUTO_CRON=30 8 * * 1\n"
                "RGA_MEETING_LOG_AUTO_SOURCE=111\n"
                "RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID=222\n"
                "RGA_GEMINI_MODEL=gemini-new\n"
                "RGA_ANNOUNCE_CHANNEL_ID=300\n"
                "RGA_ACTIVITY_ROLE_IDS=66\n"
            ),
        )
        fake_scheduler = MagicMock()
        with (
            patch("main.MeetingLogScheduler", return_value=fake_scheduler) as cls,
            self.assertLogs("rga_assistant", level="INFO") as logs,
        ):
            changed = client.reload_config_if_changed()

        self.assertTrue(changed)
        self.assertEqual(client.config.github_notify_channel_id, 123)
        self.assertEqual(client.config.todo_role_ids, (44,))
        self.assertEqual(client.config.todo_remind_channel_id, 333)
        self.assertEqual(client.config.todo_webhook_secret, "relay-secret")
        self.assertEqual(client.config.meeting_log_role_ids, (55,))
        self.assertEqual(
            client.config.meeting_log_cron.expression, "30 8 * * 1"
        )
        self.assertEqual(client.config.meeting_log_auto_source_channels, (111,))
        self.assertEqual(client.config.meeting_log_auto_post_channel_id, 222)
        self.assertEqual(client.config.announce_channel_id, 300)
        self.assertEqual(client.config.activity_role_ids, (66,))
        client.meeting_client.update_config.assert_called_once_with(
            api_key="gemini-key", model="gemini-new"
        )
        cls.assert_called_once_with(
            client,
            client.config,
            client.meeting_log_database,
            client.meeting_client,
        )
        fake_scheduler.start.assert_called_once_with()
        output = "\n".join(logs.output)
        self.assertIn("Reloaded .setting", output)
        self.assertNotIn("relay-secret", output)
        self.assertNotIn("gemini-key", output)


if __name__ == "__main__":
    unittest.main()
