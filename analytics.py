import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import discord
from discord import app_commands

from analytics_database import AnalyticsDatabase
from config import Config
from embeds import (
    COLOR_INFO,
    MAX_DESCRIPTION,
    MAX_FIELD_VALUE,
    error_embed,
    truncate,
)


JST = timezone(timedelta(hours=9))
REGULAR_WINDOW_DAYS = 30
REGULAR_MIN_ACTIVE_DAYS = 10
EXCERPT_MAX_LENGTH = 120

logger = logging.getLogger("rga_assistant.analytics")

_WHITESPACE_PATTERN = re.compile(r"\s+")
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
_NORMAL_MESSAGE_TYPES = frozenset(
    {
        discord.MessageType.default,
        discord.MessageType.reply,
        discord.MessageType.thread_starter_message,
    }
)


def to_jst_date(value: datetime) -> date:
    """Return the JST calendar date of an aware datetime."""
    return value.astimezone(JST).date()


def parse_jst_date(value: str) -> date:
    """Parse a ``YYYY-MM-DD`` date string."""
    text = value.strip()
    if not _DATE_PATTERN.fullmatch(text):
        raise ValueError("Date must be in YYYY-MM-DD format.")
    return date.fromisoformat(text)


def make_excerpt(content: str, limit: int = EXCERPT_MAX_LENGTH) -> str:
    """Build a one-line excerpt from the first non-empty line of content."""
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        collapsed = _WHITESPACE_PATTERN.sub(" ", stripped)
        if len(collapsed) <= limit:
            return collapsed
        return collapsed[: limit - 1] + "…"
    return ""


def average_interval_days(
    active_days: int,
    window_days: int = REGULAR_WINDOW_DAYS,
) -> float | None:
    """Return the average days between active days, rounded half-up to 0.1."""
    if active_days <= 0:
        return None
    value = Decimal(window_days) / Decimal(active_days)
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def emoji_key(emoji: discord.PartialEmoji | discord.Emoji | str) -> str:
    """Return a stable key for a unicode or custom Discord emoji."""
    if isinstance(emoji, str):
        return emoji
    if emoji.id is None:
        return emoji.name or ""
    return f"{emoji.name}:{emoji.id}"


def is_normal_message_type(message_type: discord.MessageType) -> bool:
    """Return whether a message type counts as normal user activity."""
    return message_type in _NORMAL_MESSAGE_TYPES


def has_activity_permission(
    is_administrator: bool,
    member_role_ids: set[int],
    required_role_ids: tuple[int, ...],
) -> bool:
    """Check administrator or configured role access; empty roles mean admin only."""
    if is_administrator:
        return True
    if not required_role_ids:
        return False
    return not member_role_ids.isdisjoint(required_role_ids)


def is_human_message_author(author: Any, webhook_id: int | None) -> bool:
    """Return whether a message was posted by a human user (not a bot/webhook)."""
    return webhook_id is None and not bool(getattr(author, "bot", False))


def is_thread_channel(channel: Any) -> bool:
    """Return whether a channel is a thread rather than a channel body."""
    return (
        isinstance(channel, discord.Thread)
        or getattr(channel, "parent_id", None) is not None
    )


def is_excluded_activity_channel(
    channel_id: int,
    parent_id: int | None,
    excluded_channel_ids: tuple[int, ...],
) -> bool:
    """Return whether a channel or its parent thread channel is excluded.

    Exclusion applies only to activity (``messages``) recording. The
    announcement channel body is still recorded as announcements even when
    its channel ID is in the excluded list.
    """
    if not excluded_channel_ids:
        return False
    if channel_id in excluded_channel_ids:
        return True
    return parent_id is not None and parent_id in excluded_channel_ids


def _escape(value: str) -> str:
    return discord.utils.escape_markdown(value)


def _format_day(value: date | datetime | str) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(JST)
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _format_posted_at(value: datetime, *, include_date: bool) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    jst = value.astimezone(JST)
    if include_date:
        return jst.strftime("%Y/%m/%d %H:%M")
    return jst.strftime("%H:%M")


def _format_reaction_summary(announcement: dict) -> str:
    reaction_count = int(announcement.get("reaction_count", 0) or 0)
    unique_reactors = int(announcement.get("unique_reactors", 0) or 0)
    summary = (
        f"リアクション: {reaction_count}件"
        f"（ユニーク{unique_reactors}人）"
    )
    reactions = announcement.get("reactions") or []
    if reactions:
        breakdown = ", ".join(
            f"{reaction.get('emoji', '')} {int(reaction.get('count', 0) or 0)}"
            for reaction in reactions
        )
        if breakdown:
            summary += f" 内訳: {breakdown}"
    return summary


def _format_announcement_link(guild_id: int, announcement: dict) -> str:
    url = (
        "https://discord.com/channels/"
        f"{guild_id}/{announcement.get('channel_id')}/"
        f"{announcement.get('message_id')}"
    )
    return f"[開く]({url})"


def _format_announcement_lines(
    announcements: list[dict],
    guild_id: int,
    *,
    include_date: bool,
) -> str:
    if not announcements:
        return "告知はありません。"
    lines: list[str] = []
    for announcement in announcements:
        posted_at = announcement.get("posted_at")
        if isinstance(posted_at, datetime):
            time_label = _format_posted_at(
                posted_at, include_date=include_date
            )
        else:
            time_label = "-"
        author_name = _escape(str(announcement.get("author_name", ""))) or "-"
        lines.append(f"- {time_label} / {author_name}")
        excerpt = _escape(str(announcement.get("excerpt", "")))
        if excerpt:
            lines.append(f"  {excerpt}")
        lines.append(f"  {_format_reaction_summary(announcement)}")
        lines.append(f"  {_format_announcement_link(guild_id, announcement)}")
    return "\n".join(lines)


def build_summary_embed(
    period_label: str,
    summary: dict,
    regular_count: int,
) -> discord.Embed:
    message_count = int(summary.get("message_count", 0) or 0)
    active_users = int(summary.get("active_users", 0) or 0)
    top_day = summary.get("top_day")
    top_day_message_count = int(
        summary.get("top_day_message_count", 0) or 0
    )
    description = f"対象期間: {period_label}"
    if message_count == 0:
        description += "\n対象期間の活動データはありません。"
    embed = discord.Embed(
        title="活動サマリー",
        description=description,
        color=COLOR_INFO,
    )
    embed.add_field(name="メッセージ数", value=str(message_count), inline=True)
    embed.add_field(name="発言者数", value=str(active_users), inline=True)
    embed.add_field(
        name="常連数（直近30日）",
        value=str(regular_count),
        inline=True,
    )
    if top_day is None:
        top_day_value = "データがありません"
    else:
        top_day_value = (
            f"{_format_day(top_day)}（{top_day_message_count}件）"
        )
    embed.add_field(name="最多日", value=top_day_value, inline=False)
    return embed


def build_day_embed(
    day: date,
    activity: dict,
    announcements: list[dict],
    guild_id: int,
) -> discord.Embed:
    message_count = int(activity.get("message_count", 0) or 0)
    active_users = int(activity.get("active_users", 0) or 0)
    embed = discord.Embed(
        title=f"日別活動（{_format_day(day)}）",
        color=COLOR_INFO,
    )
    if message_count == 0:
        embed.description = "この日の活動データはありません。"
    embed.add_field(name="メッセージ数", value=str(message_count), inline=True)
    embed.add_field(name="発言者数", value=str(active_users), inline=True)
    embed.add_field(
        name="告知",
        value=truncate(
            _format_announcement_lines(
                announcements, guild_id, include_date=False
            ),
            MAX_FIELD_VALUE,
        ),
        inline=False,
    )
    return embed


def build_regulars_embed(regulars: list[dict]) -> discord.Embed:
    embed = discord.Embed(
        title="常連一覧（直近30日）",
        color=COLOR_INFO,
    )
    embed.set_footer(text="常連の基準: 直近30日で10日以上発言")
    if not regulars:
        embed.description = "条件に一致する常連はありません。"
        return embed
    lines: list[str] = []
    for index, regular in enumerate(regulars, start=1):
        display_name = regular.get("display_name") or regular.get("user_id", "")
        name = _escape(str(display_name)) or "-"
        active_days = int(regular.get("active_days", 0) or 0)
        message_count = int(regular.get("message_count", 0) or 0)
        interval = average_interval_days(active_days)
        interval_text = "-" if interval is None else f"{interval:.1f}日"
        lines.append(
            f"{index}. {name} — 発言日数 {active_days}日 / "
            f"発言数 {message_count}件 / 平均間隔の目安 {interval_text}"
        )
    embed.description = truncate("\n".join(lines), MAX_DESCRIPTION)
    return embed


def build_announcements_embed(
    announcements: list[dict],
    guild_id: int,
) -> discord.Embed:
    return discord.Embed(
        title="告知一覧",
        description=truncate(
            _format_announcement_lines(
                announcements, guild_id, include_date=True
            ),
            MAX_DESCRIPTION,
        ),
        color=COLOR_INFO,
    )


class ActivityCommands(app_commands.Group):
    """Slash commands under ``/activity``."""

    def __init__(self, config: Config, database: AnalyticsDatabase) -> None:
        super().__init__(
            name="activity",
            description="活動量と告知の反応を確認します",
        )
        self.config = config
        self.database = database

    async def _ensure_permission(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        guild_permissions = getattr(member, "guild_permissions", None)
        roles = getattr(member, "roles", None)
        if guild_permissions is None or roles is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "このコマンドはサーバー内でのみ実行できます。"
                ),
                ephemeral=True,
            )
            return False
        if has_activity_permission(
            bool(getattr(guild_permissions, "administrator", False)),
            {role.id for role in roles},
            getattr(self.config, "activity_role_ids", ()),
        ):
            return True
        await interaction.response.send_message(
            embed=error_embed(
                "活動分析を確認する権限がありません。"
                "運営に確認してください。"
            ),
            ephemeral=True,
        )
        return False

    async def _ensure_guild_id(
        self, interaction: discord.Interaction
    ) -> int | None:
        guild = getattr(interaction, "guild", None)
        guild_id = getattr(guild, "id", None)
        if guild_id is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "このコマンドはサーバー内でのみ実行できます。"
                ),
                ephemeral=True,
            )
            return None
        target_guild_id = getattr(self.config, "activity_guild_id", None)
        if target_guild_id is None or guild_id != target_guild_id:
            await interaction.response.send_message(
                embed=error_embed(
                    "このコマンドは設定された分析対象サーバーでのみ"
                    "実行できます。"
                ),
                ephemeral=True,
            )
            return None
        return target_guild_id

    async def _report_failure(self, interaction: discord.Interaction) -> None:
        await interaction.followup.send(
            embed=error_embed("集計に失敗しました。"),
            ephemeral=True,
        )

    @app_commands.command(
        name="summary", description="活動量のサマリーを表示します。"
    )
    @app_commands.describe(days="集計期間の日数（1〜365、既定30）")
    async def summary(
        self, interaction: discord.Interaction, days: int = 30
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        guild_id = await self._ensure_guild_id(interaction)
        if guild_id is None:
            return
        if not 1 <= days <= 365:
            await interaction.response.send_message(
                embed=error_embed(
                    "days は1〜365の範囲で指定してください。"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        today = datetime.now(JST).date()
        start_date = today - timedelta(days=days - 1)
        try:
            summary = await self.database.fetch_period_summary(
                guild_id, start_date, today
            )
            regular_count = await self.database.count_regulars(
                guild_id, today
            )
        except Exception as exc:
            logger.error(
                "Failed to aggregate activity summary: %s",
                type(exc).__name__,
            )
            await self._report_failure(interaction)
            return

        period_label = (
            f"直近{days}日（{start_date.isoformat()}〜{today.isoformat()}）"
        )
        await interaction.followup.send(
            embed=build_summary_embed(period_label, summary, regular_count),
            ephemeral=True,
        )

    @app_commands.command(
        name="day", description="指定日の活動と告知を表示します。"
    )
    @app_commands.describe(date="対象日（YYYY-MM-DD、日本時間）")
    async def day(
        self, interaction: discord.Interaction, date: str
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        guild_id = await self._ensure_guild_id(interaction)
        if guild_id is None:
            return
        try:
            target_day = parse_jst_date(date)
        except (ValueError, AttributeError, TypeError):
            await interaction.response.send_message(
                embed=error_embed(
                    "日付は `YYYY-MM-DD` 形式で指定してください。"
                    "例: 2026-12-26"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        try:
            activity = await self.database.fetch_day_activity(
                guild_id, target_day
            )
            if getattr(self.config, "announce_channel_id", None) is not None:
                announcements = (
                    await self.database.fetch_announcements_for_day(
                        guild_id, target_day
                    )
                )
            else:
                announcements = []
        except Exception as exc:
            logger.error(
                "Failed to aggregate activity day: %s",
                type(exc).__name__,
            )
            await self._report_failure(interaction)
            return

        await interaction.followup.send(
            embed=build_day_embed(
                target_day, activity, announcements, guild_id
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="regulars", description="常連の一覧を表示します。"
    )
    @app_commands.describe(limit="表示件数（1〜25、既定10）")
    async def regulars(
        self, interaction: discord.Interaction, limit: int = 10
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        guild_id = await self._ensure_guild_id(interaction)
        if guild_id is None:
            return
        if not 1 <= limit <= 25:
            await interaction.response.send_message(
                embed=error_embed(
                    "limit は1〜25の範囲で指定してください。"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        today = datetime.now(JST).date()
        try:
            regulars = await self.database.fetch_regulars(
                guild_id, today, limit=limit
            )
        except Exception as exc:
            logger.error(
                "Failed to aggregate activity regulars: %s",
                type(exc).__name__,
            )
            await self._report_failure(interaction)
            return

        await interaction.followup.send(
            embed=build_regulars_embed(regulars),
            ephemeral=True,
        )

    @app_commands.command(
        name="announcements",
        description="告知とリアクションの一覧を表示します。",
    )
    @app_commands.describe(limit="表示件数（1〜25、既定10）")
    async def announcements(
        self, interaction: discord.Interaction, limit: int = 10
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        guild_id = await self._ensure_guild_id(interaction)
        if guild_id is None:
            return
        if not 1 <= limit <= 25:
            await interaction.response.send_message(
                embed=error_embed(
                    "limit は1〜25の範囲で指定してください。"
                ),
                ephemeral=True,
            )
            return
        if getattr(self.config, "announce_channel_id", None) is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "告知チャンネルが設定されていません"
                    "（RGA_ANNOUNCE_CHANNEL_ID）。"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        today = datetime.now(JST).date()
        try:
            announcements = await self.database.fetch_announcements(
                guild_id,
                None,
                today,
                limit=limit,
                order="newest",
            )
        except Exception as exc:
            logger.error(
                "Failed to aggregate activity announcements: %s",
                type(exc).__name__,
            )
            await self._report_failure(interaction)
            return

        await interaction.followup.send(
            embed=build_announcements_embed(announcements, guild_id),
            ephemeral=True,
        )


class AnalyticsTracker:
    """Record Discord activity and announcement events into the analytics DB.

    Public entry points catch and log exceptions so failures in the separate
    analytics database never stop existing bot features.
    """

    def __init__(self, config: Config, database: AnalyticsDatabase) -> None:
        self.config = config
        self.database = database

    async def process_message(
        self, message: discord.Message, *, raise_on_error: bool = False
    ) -> None:
        try:
            await self._process_message(message)
        except Exception:
            if raise_on_error:
                raise
            logger.exception(
                "Failed to record analytics for message %s",
                getattr(message, "id", None),
            )

    async def _process_message(self, message: discord.Message) -> None:
        guild = getattr(message, "guild", None)
        if (
            self.config.activity_guild_id is None
            or guild is None
            or guild.id != self.config.activity_guild_id
        ):
            return
        message_type = getattr(message, "type", discord.MessageType.default)
        if not is_normal_message_type(message_type):
            return
        channel = message.channel
        parent_id = getattr(channel, "parent_id", None)
        excluded_from_activity = is_excluded_activity_channel(
            channel.id,
            parent_id,
            self.config.activity_excluded_channel_ids,
        )

        author = message.author
        if not excluded_from_activity and is_human_message_author(
            author, getattr(message, "webhook_id", None)
        ):
            await self.database.record_message(
                message_id=message.id,
                guild_id=guild.id,
                channel_id=channel.id,
                user_id=author.id,
                posted_at=message.created_at,
            )
            await self.database.upsert_user(author.id, author.display_name)

        if (
            self.config.announce_channel_id is not None
            and channel.id == self.config.announce_channel_id
            and not is_thread_channel(channel)
        ):
            await self.database.record_announcement(
                message_id=message.id,
                channel_id=channel.id,
                author_id=author.id,
                author_name=author.display_name,
                posted_at=message.created_at,
                excerpt=make_excerpt(message.content or ""),
            )

    async def record_reaction_add(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        try:
            await self._record_reaction_add(payload)
        except Exception:
            logger.exception(
                "Failed to record analytics reaction add for message %s",
                getattr(payload, "message_id", None),
            )

    async def _record_reaction_add(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        if not self._is_tracked_announcement_target(
            payload.guild_id, payload.channel_id
        ):
            return
        member = getattr(payload, "member", None)
        if member is not None and getattr(member, "bot", False):
            return
        display_name = (
            getattr(member, "display_name", None)
            if member is not None
            else None
        )
        await self.database.add_reaction(
            message_id=payload.message_id,
            user_id=payload.user_id,
            emoji=emoji_key(payload.emoji),
            display_name=display_name,
        )

    async def record_reaction_remove(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        try:
            await self._record_reaction_remove(payload)
        except Exception:
            logger.exception(
                "Failed to record analytics reaction remove for message %s",
                getattr(payload, "message_id", None),
            )

    async def _record_reaction_remove(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        if not self._is_tracked_announcement_target(
            payload.guild_id, payload.channel_id
        ):
            return
        member = getattr(payload, "member", None)
        if member is not None and getattr(member, "bot", False):
            return
        await self.database.remove_reaction(
            message_id=payload.message_id,
            user_id=payload.user_id,
            emoji=emoji_key(payload.emoji),
        )

    async def record_message_delete(
        self, payload: discord.RawMessageDeleteEvent
    ) -> None:
        try:
            await self._record_message_delete(payload)
        except Exception:
            logger.exception(
                "Failed to record analytics message delete for message %s",
                getattr(payload, "message_id", None),
            )

    async def _record_message_delete(
        self, payload: discord.RawMessageDeleteEvent
    ) -> None:
        if not self._is_tracked_announcement_target(
            payload.guild_id, payload.channel_id
        ):
            return
        await self.database.mark_announcement_deleted(payload.message_id)

    async def record_member_update(
        self, before: discord.Member, after: discord.Member
    ) -> None:
        try:
            await self._record_member_update(before, after)
        except Exception:
            logger.exception(
                "Failed to record analytics member update for user %s",
                getattr(after, "id", None),
            )

    async def _record_member_update(
        self, before: discord.Member, after: discord.Member
    ) -> None:
        guild = getattr(after, "guild", None)
        if (
            self.config.activity_guild_id is None
            or guild is None
            or guild.id != self.config.activity_guild_id
        ):
            return
        if getattr(after, "bot", False):
            return
        if before.display_name == after.display_name:
            return
        await self.database.update_user_display_name(
            after.id, after.display_name
        )

    async def sync_recent_announcements(
        self, guild: discord.Guild, since: datetime
    ) -> None:
        try:
            await self._sync_recent_announcements(guild, since)
        except Exception:
            logger.exception(
                "Failed to sync recent announcements for guild %s",
                getattr(guild, "id", None),
            )

    async def _sync_recent_announcements(
        self, guild: discord.Guild, since: datetime
    ) -> None:
        if (
            self.config.activity_guild_id is None
            or guild is None
            or guild.id != self.config.activity_guild_id
        ):
            return
        channel_id = self.config.announce_channel_id
        if channel_id is None:
            return
        channel = guild.get_channel(channel_id)
        if channel is None:
            logger.warning(
                "Announcement channel %s was not found for analytics sync",
                channel_id,
            )
            return
        async for message in channel.history(limit=1000, after=since):
            created_at = getattr(message, "created_at", None)
            if created_at is not None and created_at < since:
                continue
            message_type = getattr(message, "type", discord.MessageType.default)
            if not is_normal_message_type(message_type):
                continue
            author = message.author
            await self.database.record_announcement(
                message_id=message.id,
                channel_id=channel_id,
                author_id=author.id,
                author_name=author.display_name,
                posted_at=message.created_at,
                excerpt=make_excerpt(message.content or ""),
            )
            await self.sync_announcement_reactions(message)

    async def sync_announcement_reactions(
        self, message: discord.Message, *, raise_on_error: bool = False
    ) -> None:
        try:
            await self._sync_announcement_reactions(message)
        except Exception:
            if raise_on_error:
                raise
            logger.exception(
                "Failed to sync analytics reactions for message %s",
                getattr(message, "id", None),
            )

    async def _sync_announcement_reactions(
        self, message: discord.Message
    ) -> None:
        reactions: list[tuple[int, str, str]] = []
        for reaction in message.reactions:
            key = emoji_key(reaction.emoji)
            async for user in reaction.users():
                if getattr(user, "bot", False):
                    continue
                display_name = getattr(user, "display_name", None) or str(user)
                reactions.append((user.id, key, display_name))
        await self.database.replace_announcement_reactions(
            message.id, reactions
        )

    def _is_tracked_announcement_target(
        self, guild_id: int | None, channel_id: int | None
    ) -> bool:
        if (
            self.config.activity_guild_id is None
            or guild_id != self.config.activity_guild_id
        ):
            return False
        return (
            self.config.announce_channel_id is not None
            and channel_id == self.config.announce_channel_id
        )
