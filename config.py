import io
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import time, timedelta
from typing import Any

from dotenv import dotenv_values, load_dotenv

from cron_schedule import CronSchedule, DEFAULT_MEETING_LOG_CRON


ENV_FILE = ".env"
SETTING_FILE = ".setting"


def load_env_files(
    setting_file: str = SETTING_FILE,
    env_file: str = ENV_FILE,
) -> None:
    """Load deployment settings and secrets from their two files.

    Both files use the KEY=VALUE (dotenv) format: secrets such as the Discord
    token and the database URL live in ``.env``, deployment-specific settings
    live in ``.setting``. Values already present in the OS environment are
    never overridden, so a later file never clobbers an earlier one; this
    leaves systemd units or shells free to pass explicit variables.
    """
    load_dotenv(dotenv_path=setting_file)
    load_dotenv(dotenv_path=env_file)


def parse_discord_ids(
    value: str,
    setting_name: str,
    allow_empty: bool = False,
) -> tuple[int, ...]:
    if allow_empty and not value.strip():
        return ()

    try:
        ids = tuple(dict.fromkeys(int(item.strip()) for item in value.split(",")))
    except ValueError as exc:
        raise ValueError(f"{setting_name} must be comma-separated integers.") from exc

    if not ids or any(value <= 0 for value in ids):
        raise ValueError(f"{setting_name} must contain positive Discord IDs.")
    return ids


def parse_category_ids(value: str) -> tuple[int, ...]:
    return parse_discord_ids(value, "Category IDs")


def parse_optional_id(value: str, setting_name: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{setting_name} must be a Discord ID.") from exc
    if parsed <= 0:
        raise ValueError(f"{setting_name} must be a positive Discord ID.")
    return parsed


def parse_remind_time(value: str, setting_name: str) -> time:
    """Parse a ``HH:MM`` local (JST) time, e.g. the daily reminder send time."""
    if not re.fullmatch(r"\d{2}:\d{2}", value.strip()):
        raise ValueError(f"{setting_name} must be a HH:MM time.")
    hour, minute = value.strip().split(":")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError(f"{setting_name} must be a valid HH:MM time.")
    return time(int(hour), int(minute))


def parse_positive_float(value: str, setting_name: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{setting_name} must be a number.") from exc
    if parsed <= 0:
        raise ValueError(f"{setting_name} must be positive.")
    return parsed


def parse_positive_int(value: str, setting_name: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{setting_name} must be an integer.") from exc
    if parsed <= 0:
        raise ValueError(f"{setting_name} must be positive.")
    return parsed


def validate_mention_targets(role_id: int | None, user_id: int | None) -> None:
    if role_id is not None and user_id is not None:
        raise ValueError(
            "Set either RGA_OPERATIONS_MENTION_ROLE_ID or "
            "RGA_OPERATIONS_MENTION_USER_ID, not both."
        )


REMINDER_UNITS_IN_SECONDS = {
    "seconds": 1,
    "minutes": 60,
    "hours": 60 * 60,
    "days": 24 * 60 * 60,
    "weeks": 7 * 24 * 60 * 60,
}


def parse_reminder_after(value: int, unit: str) -> timedelta:
    if value <= 0:
        raise ValueError("Reminder interval must be positive.")
    normalized_unit = unit.strip().lower()
    seconds_per_unit = REMINDER_UNITS_IN_SECONDS.get(normalized_unit)
    if seconds_per_unit is None:
        choices = ", ".join(REMINDER_UNITS_IN_SECONDS)
        raise ValueError(f"RGA_REMINDER_UNIT must be one of: {choices}.")
    return timedelta(seconds=value * seconds_per_unit)


REMINDER_TARGETS = {
    "ticket": ("ticket",),
    "operations": ("operations",),
    "both": ("ticket", "operations"),
}


def parse_reminder_targets(value: str) -> tuple[str, ...]:
    normalized = value.strip().lower()
    targets = REMINDER_TARGETS.get(normalized)
    if targets is None:
        choices = ", ".join(REMINDER_TARGETS)
        raise ValueError(f"RGA_REMINDER_TARGET must be one of: {choices}.")
    return targets


def parse_trigger_texts(value: str) -> tuple[str, ...]:
    """Parse the comma-separated cancel keywords, preserving order and deduping."""
    texts = tuple(
        dict.fromkeys(item.strip() for item in value.split(",") if item.strip())
    )
    if not texts:
        raise ValueError("RGA_REMINDER_TRIGGER_TEXT is required.")
    return texts


CANCEL_TRIGGERS = {
    "image": "image",
    "keyword": "keyword",
}


def parse_cancel_trigger(value: str) -> str:
    """Parse the ticket reminder cancellation condition (image or keyword)."""
    normalized = value.strip().lower()
    if normalized not in CANCEL_TRIGGERS:
        choices = ", ".join(CANCEL_TRIGGERS)
        raise ValueError(f"RGA_REMINDER_CANCEL_TRIGGER must be one of: {choices}.")
    return normalized


APPLICATION_STATUS_MODES = {
    "simple": "simple",
    "jev": "jev",
}


def parse_application_status_mode(value: str) -> str:
    """Parse the application status detection mode (simple or jev)."""
    normalized = value.strip().lower()
    if normalized not in APPLICATION_STATUS_MODES:
        choices = ", ".join(APPLICATION_STATUS_MODES)
        raise ValueError(
            f"RGA_APPLICATION_STATUS_MODE must be one of: {choices}."
        )
    return normalized


def parse_todo_endpoint_settings(
    base_url: str | None,
    list_token: str | None,
) -> tuple[str | None, str | None]:
    """Validate the TodoTodo endpoint settings as a set.

    Both values live in ``.env`` and enable the integration together; a
    half-configured state would silently break TODO registration, so it is
    rejected instead.
    """
    base_url = (base_url or "").strip() or None
    list_token = (list_token or "").strip() or None
    if (base_url is None) != (list_token is None):
        raise ValueError(
            "RGA_TODO_BASE_URL and RGA_TODO_LIST_TOKEN must be set together "
            "(both in .env) to enable the TodoTodo integration."
        )
    return base_url, list_token


def parse_channel_mappings(
    value: str,
    setting_name: str,
) -> tuple[tuple[int, int], ...]:
    """Parse ``category_id:channel_id`` pairs separated by commas.

    Duplicate categories are rejected so a typo cannot silently reroute
    notifications; the returned tuple preserves the configured order.
    """
    mappings: dict[int, int] = {}
    for item in value.split(","):
        entry = item.strip()
        if not entry:
            continue
        category_text, separator, channel_text = entry.partition(":")
        if not separator:
            raise ValueError(
                f"{setting_name} entries must be category_id:channel_id pairs."
            )
        try:
            category_id = int(category_text.strip())
            channel_id = int(channel_text.strip())
        except ValueError as exc:
            raise ValueError(
                f"{setting_name} entries must be category_id:channel_id pairs."
            ) from exc
        if category_id <= 0 or channel_id <= 0:
            raise ValueError(f"{setting_name} must contain positive Discord IDs.")
        if category_id in mappings:
            raise ValueError(f"{setting_name} must not list the same category twice.")
        mappings[category_id] = channel_id
    return tuple(mappings.items())


def parse_github_repos(value: str) -> tuple[str, ...]:
    """Parse ``owner/repo`` entries for GitHub push notifications.

    Matching is case-insensitive, so entries are normalized to lower case and
    deduplicated while preserving the configured order. An empty value means
    every repository that delivers a webhook is accepted.
    """
    repos: dict[str, None] = {}
    for item in value.split(","):
        entry = item.strip()
        if not entry:
            continue
        parts = entry.split("/")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise ValueError("RGA_GITHUB_REPOS entries must be owner/repo pairs.")
        normalized = f"{parts[0].strip()}/{parts[1].strip()}".lower()
        repos[normalized] = None
    return tuple(repos)


@dataclass(frozen=True)
class Config:
    discord_token: str
    ticket_category_ids: tuple[int, ...]
    excluded_channel_ids: tuple[int, ...]
    cancel_trigger: str
    reminder_trigger_texts: tuple[str, ...]
    reminder_after: timedelta
    reminder_targets: tuple[str, ...]
    retention_days: int
    operations_channel_id: int | None
    application_notify_channels: tuple[tuple[int, int], ...]
    operations_mention_role_id: int | None
    operations_mention_user_id: int | None
    retry_base_seconds: float
    retry_max_seconds: float
    retry_max_attempts: int
    database_url: str
    lecture_role_ids: tuple[int, ...]
    lecture_reminder_minutes: int
    lecture_announce_channel_id: int | None
    application_status_mode: str
    jev_api_key: str | None
    jev_model: str
    jev_confidence_threshold: float
    jev_history_limit: int
    jev_evaluation_cooldown_seconds: float
    todo_base_url: str | None
    todo_list_token: str | None
    todo_role_ids: tuple[int, ...]
    todo_excluded_user_ids: tuple[int, ...]
    todo_decide_channels: tuple[tuple[int, int], ...]
    todo_remind_channel_id: int | None
    todo_remind_time: time
    todo_webhook_secret: str | None
    todo_webhook_port: int | None
    gemini_api_key: str | None
    gemini_model: str
    meeting_log_role_ids: tuple[int, ...]
    meeting_log_auto_source_channels: tuple[int, ...] = ()
    meeting_log_auto_post_channel_id: int | None = None
    meeting_log_cron: CronSchedule = field(
        default_factory=lambda: CronSchedule.parse(DEFAULT_MEETING_LOG_CRON)
    )
    meeting_log_window: timedelta = timedelta(hours=72)
    analytics_database_url: str | None = None
    activity_guild_id: int | None = None
    announce_channel_id: int | None = None
    activity_role_ids: tuple[int, ...] = ()
    activity_excluded_channel_ids: tuple[int, ...] = ()
    github_notify_channel_id: int | None = None
    github_webhook_secret: str | None = None
    github_repos: tuple[str, ...] = ()


def build_config(env: Mapping[str, str]) -> Config:
    token = env.get("DISCORD_TOKEN")
    if not token:
        raise ValueError("DISCORD_TOKEN is required.")

    try:
        category_ids = parse_category_ids(
            env.get(
                "RGA_TICKET_CATEGORY_IDS",
                env.get("RGA_TICKET_CATEGORY_ID", ""),
            )
        )
        excluded_channel_ids = parse_discord_ids(
            env.get("RGA_EXCLUDED_CHANNEL_IDS", ""),
            "RGA_EXCLUDED_CHANNEL_IDS",
            allow_empty=True,
        )
        reminder_value = int(
            env.get(
                "RGA_REMINDER_VALUE",
                env.get("RGA_REMINDER_DAYS", "14"),
            )
        )
    except ValueError as exc:
        raise ValueError(
            "RGA_TICKET_CATEGORY_IDS (or legacy RGA_TICKET_CATEGORY_ID) and "
            "the reminder interval must contain valid values."
        ) from exc

    cancel_trigger = parse_cancel_trigger(
        env.get("RGA_REMINDER_CANCEL_TRIGGER", "image")
    )
    trigger_texts: tuple[str, ...] = ()
    if cancel_trigger == "keyword":
        trigger_texts = parse_trigger_texts(
            env.get("RGA_REMINDER_TRIGGER_TEXT", "")
        )

    if reminder_value <= 0:
        raise ValueError("RGA_REMINDER_VALUE must be positive.")

    reminder_after = parse_reminder_after(
        reminder_value,
        env.get("RGA_REMINDER_UNIT", "days"),
    )

    reminder_targets = parse_reminder_targets(
        env.get("RGA_REMINDER_TARGET", "ticket")
    )
    operations_channel_id = parse_optional_id(
        env.get("RGA_OPERATIONS_CHANNEL_ID", ""),
        "RGA_OPERATIONS_CHANNEL_ID",
    )
    application_notify_channels = parse_channel_mappings(
        env.get("RGA_APPLICATION_NOTIFY_CHANNELS", ""),
        "RGA_APPLICATION_NOTIFY_CHANNELS",
    )
    if "operations" in reminder_targets and operations_channel_id is None:
        raise ValueError(
            "RGA_OPERATIONS_CHANNEL_ID is required when RGA_REMINDER_TARGET is "
            "operations or both."
        )
    operations_mention_role_id = parse_optional_id(
        env.get("RGA_OPERATIONS_MENTION_ROLE_ID", ""),
        "RGA_OPERATIONS_MENTION_ROLE_ID",
    )
    operations_mention_user_id = parse_optional_id(
        env.get("RGA_OPERATIONS_MENTION_USER_ID", ""),
        "RGA_OPERATIONS_MENTION_USER_ID",
    )
    validate_mention_targets(operations_mention_role_id, operations_mention_user_id)

    retry_base_seconds = parse_positive_float(
        env.get("RGA_RETRY_BASE_SECONDS", "60"),
        "RGA_RETRY_BASE_SECONDS",
    )
    retry_max_seconds = parse_positive_float(
        env.get("RGA_RETRY_MAX_SECONDS", "21600"),
        "RGA_RETRY_MAX_SECONDS",
    )
    retry_max_attempts = parse_positive_int(
        env.get("RGA_RETRY_MAX_ATTEMPTS", "6"),
        "RGA_RETRY_MAX_ATTEMPTS",
    )
    retention_days = parse_positive_int(
        env.get("RGA_RETENTION_DAYS", "90"),
        "RGA_RETENTION_DAYS",
    )

    database_url = env.get("RGA_DATABASE_URL", "").strip()
    if not database_url:
        raise ValueError(
            "RGA_DATABASE_URL is required "
            "(例: postgresql://user:password@localhost:5432/rga)."
        )
    lecture_role_ids = parse_discord_ids(
        env.get("RGA_LECTURE_ROLE_IDS", ""),
        "RGA_LECTURE_ROLE_IDS",
        allow_empty=True,
    )
    lecture_reminder_minutes = parse_positive_int(
        env.get("RGA_LECTURE_REMINDER_MINUTES", "15"),
        "RGA_LECTURE_REMINDER_MINUTES",
    )
    lecture_announce_channel_id = parse_optional_id(
        env.get("RGA_LECTURE_ANNOUNCE_CHANNEL_ID", ""),
        "RGA_LECTURE_ANNOUNCE_CHANNEL_ID",
    )

    application_status_mode = parse_application_status_mode(
        env.get("RGA_APPLICATION_STATUS_MODE", "simple")
    )
    jev_api_key = env.get("RGA_JEV_API_KEY", "").strip() or None
    if application_status_mode == "jev" and jev_api_key is None:
        raise ValueError(
            "RGA_JEV_API_KEY is required when RGA_APPLICATION_STATUS_MODE is jev."
        )
    jev_model = env.get("RGA_JEV_MODEL", "typesafe/jev-1.14").strip()
    if not jev_model:
        raise ValueError("RGA_JEV_MODEL must not be empty.")
    jev_confidence_threshold = parse_positive_float(
        env.get("RGA_JEV_CONFIDENCE_THRESHOLD", "0.7"),
        "RGA_JEV_CONFIDENCE_THRESHOLD",
    )
    if not 0 < jev_confidence_threshold < 1:
        raise ValueError(
            "RGA_JEV_CONFIDENCE_THRESHOLD must be a number between 0 and 1."
        )
    jev_history_limit = parse_positive_int(
        env.get("RGA_JEV_HISTORY_LIMIT", "50"),
        "RGA_JEV_HISTORY_LIMIT",
    )
    jev_evaluation_cooldown_seconds = parse_positive_float(
        env.get("RGA_JEV_EVALUATION_COOLDOWN_SECONDS", "600"),
        "RGA_JEV_EVALUATION_COOLDOWN_SECONDS",
    )
    todo_base_url, todo_list_token = parse_todo_endpoint_settings(
        env.get("RGA_TODO_BASE_URL"),
        env.get("RGA_TODO_LIST_TOKEN"),
    )
    todo_webhook_secret = env.get("RGA_TODO_WEBHOOK_SECRET", "").strip() or None
    # Single shared receiver for TodoTodo and GitHub webhooks. RGA_WEBHOOK_PORT
    # is the preferred name; RGA_TODO_WEBHOOK_PORT remains supported.
    webhook_port_raw = env.get("RGA_WEBHOOK_PORT")
    webhook_port_name = "RGA_WEBHOOK_PORT"
    if not (webhook_port_raw and webhook_port_raw.strip()):
        webhook_port_raw = env.get("RGA_TODO_WEBHOOK_PORT")
        webhook_port_name = "RGA_TODO_WEBHOOK_PORT"
    todo_webhook_port = (
        parse_positive_int(webhook_port_raw, webhook_port_name)
        if webhook_port_raw and webhook_port_raw.strip()
        else None
    )
    # Secret is optional; if not set, webhook runs without HMAC signature verification
    # Port is required if secret is configured
    if todo_webhook_port is None and todo_webhook_secret is not None:
        raise ValueError(
            "RGA_WEBHOOK_PORT (or RGA_TODO_WEBHOOK_PORT) must be set if "
            "RGA_TODO_WEBHOOK_SECRET is configured."
        )
    github_notify_channel_id = parse_optional_id(
        env.get("RGA_GITHUB_NOTIFY_CHANNEL_ID", ""),
        "RGA_GITHUB_NOTIFY_CHANNEL_ID",
    )
    github_webhook_secret = (
        env.get("RGA_GITHUB_WEBHOOK_SECRET", "").strip() or None
    )
    github_repos = parse_github_repos(env.get("RGA_GITHUB_REPOS", ""))
    if github_notify_channel_id is not None and todo_webhook_port is None:
        raise ValueError(
            "RGA_WEBHOOK_PORT (or RGA_TODO_WEBHOOK_PORT) must be set when "
            "RGA_GITHUB_NOTIFY_CHANNEL_ID is configured."
        )
    if github_notify_channel_id is None and (
        github_webhook_secret is not None or github_repos
    ):
        raise ValueError(
            "RGA_GITHUB_NOTIFY_CHANNEL_ID is required when GitHub webhook "
            "settings are configured."
        )
    todo_role_ids = parse_discord_ids(
        env.get("RGA_TODO_ROLE_IDS", ""),
        "RGA_TODO_ROLE_IDS",
        allow_empty=True,
    )
    todo_excluded_user_ids = parse_discord_ids(
        env.get("RGA_TODO_EXCLUDED_USER_IDS", ""),
        "RGA_TODO_EXCLUDED_USER_IDS",
        allow_empty=True,
    )
    todo_decide_channels = parse_channel_mappings(
        env.get("RGA_TODO_DECIDE_CHANNELS", ""),
        "RGA_TODO_DECIDE_CHANNELS",
    )
    todo_remind_channel_id = parse_optional_id(
        env.get("RGA_TODO_REMIND_CHANNEL_ID", ""),
        "RGA_TODO_REMIND_CHANNEL_ID",
    )
    todo_remind_time = parse_remind_time(
        env.get("RGA_TODO_REMIND_TIME", "19:00"),
        "RGA_TODO_REMIND_TIME",
    )
    gemini_api_key = env.get("RGA_GEMINI_API_KEY", "").strip() or None
    gemini_model = env.get("RGA_GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not gemini_model:
        raise ValueError("RGA_GEMINI_MODEL must not be empty.")
    meeting_log_role_ids = parse_discord_ids(
        env.get("RGA_MEETING_LOG_ROLE_IDS", ""),
        "RGA_MEETING_LOG_ROLE_IDS",
        allow_empty=True,
    )
    meeting_log_window_hours_text = env.get(
        "RGA_MEETING_LOG_WINDOW_HOURS",
        "72",
    ).strip()
    meeting_log_window_hours = parse_positive_int(
        meeting_log_window_hours_text,
        "RGA_MEETING_LOG_WINDOW_HOURS",
    )
    meeting_log_window = timedelta(hours=meeting_log_window_hours)
    meeting_log_auto_source_channels = parse_discord_ids(
        env.get("RGA_MEETING_LOG_AUTO_SOURCE", ""),
        "RGA_MEETING_LOG_AUTO_SOURCE",
        allow_empty=True,
    )
    meeting_log_auto_post_channel_id = parse_optional_id(
        env.get("RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID", ""),
        "RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID",
    )
    meeting_log_cron = CronSchedule.parse(
        env.get("RGA_MEETING_LOG_AUTO_CRON", DEFAULT_MEETING_LOG_CRON).strip(),
        "RGA_MEETING_LOG_AUTO_CRON",
    )
    analytics_database_url = (
        env.get("RGA_ANALYTICS_DATABASE_URL", "").strip() or None
    )
    activity_guild_id = parse_optional_id(
        env.get("RGA_ACTIVITY_GUILD_ID", ""),
        "RGA_ACTIVITY_GUILD_ID",
    )
    announce_channel_id = parse_optional_id(
        env.get("RGA_ANNOUNCE_CHANNEL_ID", ""),
        "RGA_ANNOUNCE_CHANNEL_ID",
    )
    activity_role_ids = parse_discord_ids(
        env.get("RGA_ACTIVITY_ROLE_IDS", ""),
        "RGA_ACTIVITY_ROLE_IDS",
        allow_empty=True,
    )
    activity_excluded_channel_ids = parse_discord_ids(
        env.get("RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS", ""),
        "RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS",
        allow_empty=True,
    )
    if analytics_database_url is not None and activity_guild_id is None:
        raise ValueError(
            "RGA_ACTIVITY_GUILD_ID is required when RGA_ANALYTICS_DATABASE_URL is set."
        )
    return Config(
        discord_token=token,
        ticket_category_ids=category_ids,
        excluded_channel_ids=excluded_channel_ids,
        cancel_trigger=cancel_trigger,
        reminder_trigger_texts=trigger_texts,
        reminder_after=reminder_after,
        reminder_targets=reminder_targets,
        retention_days=retention_days,
        operations_channel_id=operations_channel_id,
        application_notify_channels=application_notify_channels,
        operations_mention_role_id=operations_mention_role_id,
        operations_mention_user_id=operations_mention_user_id,
        retry_base_seconds=retry_base_seconds,
        retry_max_seconds=retry_max_seconds,
        retry_max_attempts=retry_max_attempts,
        database_url=database_url,
        lecture_role_ids=lecture_role_ids,
        lecture_reminder_minutes=lecture_reminder_minutes,
        lecture_announce_channel_id=lecture_announce_channel_id,
        application_status_mode=application_status_mode,
        jev_api_key=jev_api_key,
        jev_model=jev_model,
        jev_confidence_threshold=jev_confidence_threshold,
        jev_history_limit=jev_history_limit,
        jev_evaluation_cooldown_seconds=jev_evaluation_cooldown_seconds,
        todo_base_url=todo_base_url,
        todo_list_token=todo_list_token,
        todo_role_ids=todo_role_ids,
        todo_excluded_user_ids=todo_excluded_user_ids,
        todo_decide_channels=todo_decide_channels,
        todo_remind_channel_id=todo_remind_channel_id,
        todo_remind_time=todo_remind_time,
        todo_webhook_secret=todo_webhook_secret,
        todo_webhook_port=todo_webhook_port,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        meeting_log_role_ids=meeting_log_role_ids,
        meeting_log_auto_source_channels=meeting_log_auto_source_channels,
        meeting_log_auto_post_channel_id=meeting_log_auto_post_channel_id,
        meeting_log_cron=meeting_log_cron,
        meeting_log_window=meeting_log_window,
        analytics_database_url=analytics_database_url,
        activity_guild_id=activity_guild_id,
        announce_channel_id=announce_channel_id,
        activity_role_ids=activity_role_ids,
        activity_excluded_channel_ids=activity_excluded_channel_ids,
        github_notify_channel_id=github_notify_channel_id,
        github_webhook_secret=github_webhook_secret,
        github_repos=github_repos,
    )


def load_config() -> Config:
    load_env_files()
    return build_config(os.environ)


# Settings that bind a connection, listener, or feature wiring at startup. A
# reload keeps their current values and reports that a restart is required.
STARTUP_ONLY_CONFIG_FIELDS = frozenset(
    {
        "discord_token",
        "database_url",
        "analytics_database_url",
        "activity_guild_id",
        "todo_base_url",
        "todo_list_token",
        "todo_webhook_port",
        "gemini_api_key",
    }
)


class ReloadableConfig:
    """Mutable handle that always exposes the current frozen ``Config``.

    Components keep this object instead of a snapshot, so replacing the active
    config is visible everywhere on the next attribute access.
    """

    def __init__(self, initial: Config) -> None:
        self._current = initial

    @property
    def current(self) -> Config:
        return self._current

    def update(self, new_config: Config) -> Config:
        previous = self._current
        self._current = new_config
        return previous

    def __getattr__(self, name: str) -> Any:
        return getattr(self._current, name)


@dataclass(frozen=True)
class ConfigReloadResult:
    config: Config
    changed_fields: tuple[str, ...]
    restart_required_fields: tuple[str, ...]


def _read_text_file(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return None


def _parse_env_values(text: str | None) -> dict[str, str]:
    if text is None:
        return {}
    values = dotenv_values(stream=io.StringIO(text))
    return {key: value for key, value in values.items() if value is not None}


def read_env_file_values(path: str) -> dict[str, str]:
    """Parse a dotenv file without mutating ``os.environ``."""
    return _parse_env_values(_read_text_file(path))


_UNSET = object()
_CONFIG_FIELD_NAMES = frozenset(item.name for item in fields(Config))


class SettingsReloader:
    """Re-read ``.setting`` and produce a validated replacement ``Config``.

    The original OS environment and the startup contents of ``.env`` are kept
    as snapshots so reloading ``.setting`` preserves their precedence. Startup
    only fields, plus any fields passed in ``locked_fields`` because the
    running process cannot apply them, stay at their current values and are
    reported in ``restart_required_fields``. On a validation error,
    ``current`` stays unchanged and the exception propagates to the caller.
    """

    def __init__(
        self,
        initial_config: Config,
        *,
        setting_file: str = SETTING_FILE,
        env_file_values: Mapping[str, str] | None = None,
        process_env: Mapping[str, str] | None = None,
        initial_setting_text: str | None | object = _UNSET,
    ) -> None:
        self.config = ReloadableConfig(initial_config)
        self._setting_file = setting_file
        self._env_file_values = dict(env_file_values or {})
        self._process_env = dict(process_env or {})
        if initial_setting_text is _UNSET:
            self._last_setting_text = _read_text_file(setting_file)
        else:
            self._last_setting_text = initial_setting_text

    @property
    def setting_file(self) -> str:
        return self._setting_file

    def check_and_reload(
        self,
        locked_fields: Iterable[str] = (),
    ) -> ConfigReloadResult | None:
        extra_locks = set(locked_fields)
        unknown = sorted(extra_locks - _CONFIG_FIELD_NAMES)
        if unknown:
            raise ValueError(
                "Unknown config fields for reload: " + ", ".join(unknown)
            )
        text = _read_text_file(self._setting_file)
        if text == self._last_setting_text:
            return None
        self._last_setting_text = text

        env = dict(self._env_file_values)
        env.update(_parse_env_values(text))
        env.update(self._process_env)
        candidate = build_config(env)

        current = self.config.current
        replacements: dict[str, Any] = {}
        restart_required: list[str] = []
        locked = STARTUP_ONLY_CONFIG_FIELDS | extra_locks
        for name in sorted(locked):
            old_value = getattr(current, name)
            new_value = getattr(candidate, name)
            if old_value != new_value:
                replacements[name] = old_value
                restart_required.append(name)
        if replacements:
            candidate = replace(candidate, **replacements)

        changed = [
            item.name
            for item in fields(Config)
            if getattr(current, item.name) != getattr(candidate, item.name)
        ]
        return ConfigReloadResult(
            config=candidate,
            changed_fields=tuple(changed),
            restart_required_fields=tuple(restart_required),
        )

    def apply(self, new_config: Config) -> Config:
        return self.config.update(new_config)


def load_config_with_reloader() -> tuple[Config, SettingsReloader]:
    """Load startup config and capture the reload snapshots for main.py."""
    process_env = dict(os.environ)
    env_file_values = read_env_file_values(ENV_FILE)
    initial_setting_text = _read_text_file(SETTING_FILE)
    initial_config = load_config()
    reloader = SettingsReloader(
        initial_config,
        setting_file=SETTING_FILE,
        env_file_values=env_file_values,
        process_env=process_env,
        initial_setting_text=initial_setting_text,
    )
    return initial_config, reloader
