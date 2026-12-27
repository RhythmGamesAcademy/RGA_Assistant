"""Backfill past Discord history into the activity analytics database.

Usage (run from the repository root):

    python -m tools.backfill_activity

The target guild is fixed by ``RGA_ACTIVITY_GUILD_ID``. All accessible text
channels (including announcement and event channels) and forum threads
(active and archived) are scanned, deduplicated, and passed to
``AnalyticsTracker``. Excluded channel IDs only exclude activity messages;
top-level messages in announcement and event channel bodies are still imported
as announcements (regular or event respectively). Message bodies and user names
are never logged; only counts and IDs are.
"""

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from typing import Any, Callable

import discord

from analytics import (
    AnalyticsTracker,
    activity_channel_names,
    is_before_analytics_start,
    is_excluded_activity_channel,
    is_normal_message_type,
    resolve_announcement_kind,
)
from analytics_database import AnalyticsDatabase
from config import Config, load_config
from database import ensure_compatible_event_loop_policy, open_pool


logger = logging.getLogger("rga_assistant.backfill_activity")

HistoryFactory = Callable[[Any], Any]


@dataclass
class BackfillStats:
    messages: int = 0
    announcements: int = 0
    skipped_channels: int = 0
    failures: int = 0


def create_client() -> discord.Client:
    intents = discord.Intents(
        guilds=True,
        messages=True,
        message_content=True,
        members=True,
    )
    return discord.Client(intents=intents)


async def _collect_threads(channel: Any) -> list[Any]:
    threads: list[Any] = []
    active = getattr(channel, "threads", None)
    if active:
        threads.extend(active)
    archived_threads = getattr(channel, "archived_threads", None)
    if callable(archived_threads):
        try:
            async for thread in archived_threads(limit=None):
                threads.append(thread)
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.warning(
                "アーカイブ済みスレッドを取得できませんでした "
                "(channel_id=%s): %s",
                getattr(channel, "id", None),
                type(exc).__name__,
            )
    return threads


def _is_excluded(config: Config, channel: Any) -> bool:
    return is_excluded_activity_channel(
        getattr(channel, "id", None),
        getattr(channel, "parent_id", None),
        config.activity_excluded_channel_ids,
        channel_names=activity_channel_names(channel),
        excluded_name_prefixes=getattr(
            config, "activity_excluded_channel_prefixes", ()
        ),
    )


async def _process_channel(
    channel: Any,
    *,
    announce_body: bool,
    tracker: AnalyticsTracker,
    history_factory: HistoryFactory | None,
    stats: BackfillStats,
) -> None:
    channel_id = getattr(channel, "id", None)
    logger.info("チャンネル処理開始 channel_id=%s", channel_id)
    channel_messages = 0
    channel_announcements = 0
    channel_failures = 0
    try:
        if history_factory is None:
            stream = channel.history(limit=None, oldest_first=True)
        else:
            stream = history_factory(channel)
        async for message in stream:
            if is_before_analytics_start(
                getattr(message, "created_at", None)
            ):
                continue
            message_id = getattr(message, "id", None)
            processed = False
            try:
                await tracker.process_message(
                    message, raise_on_error=True
                )
            except Exception as exc:
                channel_failures += 1
                stats.failures += 1
                logger.error(
                    "メッセージの記録に失敗しました (message_id=%s): %s",
                    message_id,
                    type(exc).__name__,
                )
            else:
                processed = True
                stats.messages += 1
                channel_messages += 1
            message_type = getattr(
                message, "type", discord.MessageType.default
            )
            if (
                processed
                and announce_body
                and is_normal_message_type(message_type)
            ):
                try:
                    await tracker.sync_announcement_reactions(
                        message, raise_on_error=True
                    )
                except Exception as exc:
                    channel_failures += 1
                    stats.failures += 1
                    logger.error(
                        "告知リアクションの同期に失敗しました "
                        "(message_id=%s): %s",
                        message_id,
                        type(exc).__name__,
                    )
                else:
                    stats.announcements += 1
                    channel_announcements += 1
    except (discord.Forbidden, discord.HTTPException) as exc:
        stats.skipped_channels += 1
        logger.warning(
            "チャンネルをスキップしました (channel_id=%s): %s",
            channel_id,
            type(exc).__name__,
        )
        return
    logger.info(
        "チャンネル処理完了 channel_id=%s messages=%s announcements=%s "
        "failures=%s",
        channel_id,
        channel_messages,
        channel_announcements,
        channel_failures,
    )


async def backfill_guild(
    guild: Any,
    tracker: AnalyticsTracker,
    config: Config,
    *,
    history_factory: HistoryFactory | None = None,
) -> BackfillStats:
    """Scan every accessible channel and thread of ``guild``."""
    stats = BackfillStats()
    seen: set[int] = set()
    entries: list[tuple[Any, bool]] = []

    def add_entry(channel: Any, *, announce_body: bool = False) -> None:
        channel_id = getattr(channel, "id", None)
        if channel_id is None or channel_id in seen:
            return
        seen.add(channel_id)
        entries.append((channel, announce_body))

    for channel in list(getattr(guild, "text_channels", ()) or ()):
        is_announce_body = (
            resolve_announcement_kind(
                getattr(channel, "id", None),
                config.announce_channel_ids,
                config.event_channel_ids,
            )
            is not None
        )
        excluded = _is_excluded(config, channel)
        if excluded and not is_announce_body:
            continue
        add_entry(channel, announce_body=is_announce_body)
        if excluded:
            continue
        for thread in await _collect_threads(channel):
            if _is_excluded(config, thread):
                continue
            add_entry(thread)

    for forum in list(getattr(guild, "forums", ()) or ()):
        if _is_excluded(config, forum):
            continue
        for thread in await _collect_threads(forum):
            if _is_excluded(config, thread):
                continue
            add_entry(thread)

    for channel, announce_body in entries:
        await _process_channel(
            channel,
            announce_body=announce_body,
            tracker=tracker,
            history_factory=history_factory,
            stats=stats,
        )

    if stats.failures:
        logger.error(
            "バックフィルで失敗が発生しました: メッセージ=%s件 告知=%s件 "
            "失敗=%s件 スキップ=%sチャンネル",
            stats.messages,
            stats.announcements,
            stats.failures,
            stats.skipped_channels,
        )
    else:
        logger.info(
            "バックフィル完了: メッセージ=%s件 告知=%s件 スキップ=%sチャンネル",
            stats.messages,
            stats.announcements,
            stats.skipped_channels,
        )
    return stats


async def _run_client(
    config: Config,
    tracker: AnalyticsTracker,
    *,
    history_factory: HistoryFactory | None = None,
) -> tuple[int, BackfillStats | None]:
    client = create_client()
    result: dict[str, Any] = {"exit_code": 0, "stats": None}

    @client.event
    async def on_ready() -> None:
        try:
            guild = client.get_guild(config.activity_guild_id)
            if guild is None:
                logger.error(
                    "対象ギルドが見つかりません: guild_id=%s",
                    config.activity_guild_id,
                )
                result["exit_code"] = 1
                return
            result["stats"] = await backfill_guild(
                guild,
                tracker,
                config,
                history_factory=history_factory,
            )
            if result["stats"].failures:
                result["exit_code"] = 1
        except Exception as exc:
            logger.error(
                "バックフィルに失敗しました: %s", type(exc).__name__
            )
            result["exit_code"] = 1
        finally:
            await client.close()

    try:
        await client.start(config.discord_token)
    finally:
        if not client.is_closed():
            await client.close()
    return result["exit_code"], result["stats"]


async def _run_backfill(
    config: Config,
    *,
    history_factory: HistoryFactory | None = None,
) -> int:
    try:
        pool = await open_pool(config.analytics_database_url)
    except Exception as exc:
        logger.error(
            "分析用データベースへの接続に失敗しました: %s",
            type(exc).__name__,
        )
        return 1
    try:
        try:
            database = AnalyticsDatabase(pool)
            await database.initialize()
        except Exception as exc:
            logger.error(
                "分析用データベースの初期化に失敗しました: %s",
                type(exc).__name__,
            )
            return 1
        tracker = AnalyticsTracker(config, database)
        try:
            exit_code, stats = await _run_client(
                config,
                tracker,
                history_factory=history_factory,
            )
        except Exception as exc:
            logger.error(
                "Discord への接続に失敗しました: %s", type(exc).__name__
            )
            return 1
        if stats is not None:
            if stats.failures:
                print(
                    f"バックフィル失敗: メッセージ {stats.messages}件 / "
                    f"告知 {stats.announcements}件 / "
                    f"スキップ {stats.skipped_channels}チャンネル / "
                    f"失敗 {stats.failures}件"
                )
            else:
                print(
                    f"バックフィル完了: メッセージ {stats.messages}件 / "
                    f"告知 {stats.announcements}件 / "
                    f"スキップ {stats.skipped_channels}チャンネル"
                )
        if stats is not None and stats.failures:
            return 1
        return exit_code
    finally:
        try:
            await pool.close()
        except Exception as exc:
            logger.error(
                "分析用データベースの切断に失敗しました: %s",
                type(exc).__name__,
            )


def run_backfill(
    config: Config,
    *,
    history_factory: HistoryFactory | None = None,
) -> int:
    """Run the backfill and return the process exit code.

    ``history_factory`` receives a channel and returns an async iterator of
    messages. When omitted, ``channel.history(limit=None, oldest_first=True)``
    is used; tests can inject a fake history source through it.
    """
    if (
        config.analytics_database_url is None
        or config.activity_guild_id is None
    ):
        print(
            "分析機能が無効です。RGA_ANALYTICS_DATABASE_URL と "
            "RGA_ACTIVITY_GUILD_ID を設定してください。",
            file=sys.stderr,
        )
        return 1
    ensure_compatible_event_loop_policy()
    return asyncio.run(
        _run_backfill(config, history_factory=history_factory)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="過去のメッセージ履歴を活動分析データベースに取り込みます。"
    )
    parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    ensure_compatible_event_loop_policy()

    try:
        config = load_config()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    return run_backfill(config)


if __name__ == "__main__":
    sys.exit(main())
