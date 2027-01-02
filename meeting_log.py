"""議事録作成コマンド ``/meeting-log`` (Phase 6) と定期作成。

Gemini API に過去 ``RGA_MEETING_LOG_WINDOW_HOURS`` 時間 (既定72時間) の
会話を渡し、おふざけ(雑談・冗談・ネタ投稿)を除外して真面目な話題だけを
抽出した議事録を生成する。定期作成では収集元チャンネル
(``RGA_MEETING_LOG_AUTO_SOURCE``) の会話を、設定した投稿先チャンネル
(``RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID``) へ投稿する。
APIキーは ``x-goog-api-key`` ヘッダで送り、ログには絶対に出力しない。
"""

import asyncio
import json
import logging
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp
import discord
import psycopg
from discord import app_commands
from discord.ext import tasks

from config import Config
from database import MeetingLogDatabase
from embeds import COLOR_INFO, MAX_DESCRIPTION, error_embed, truncate

logger = logging.getLogger("rga_assistant")

# 収集対象の基本窓 (前回議事録が24時間以内なら差分のみ)。
WINDOW = timedelta(hours=24)
COLLECTION_LIMIT = 1000
MESSAGE_BODY_LIMIT = 500

# 大量メッセージ時の分割統合 (設計 §7): 全文がこのしきい値を超えると
# メッセージ単位でチャンクに分け、1チャンク目標 CHUNK_TARGET_CHARS。
CHUNK_SPLIT_THRESHOLD = 25000
CHUNK_TARGET_CHARS = 20000

# Bot 内の JST 固定 (main.py と同じ扱い)。
JST = timezone(timedelta(hours=9), name="JST")

# 定期作成のチェック間隔と、失敗時の再試行を抑える間隔。
MEETING_LOG_TICK_SECONDS = 60
MEETING_LOG_AUTO_RETRY_DELAY = timedelta(hours=1)


def compute_since(
    latest: dict[str, Any] | None,
    now: datetime,
    window: timedelta = WINDOW,
) -> datetime:
    """Return the timestamp from which messages should be collected.

    A recent log narrows the window to its ``covered_until``; anything older
    (or absent) restarts the full configured window.
    psycopg returns aware datetimes, so no conversion is needed here.
    """
    if latest is None or now - latest["created_at"] >= window:
        return now - window
    return latest["covered_until"]


def collectable_entries(
    entries: Iterable[tuple[datetime, bool, str, str]],
) -> list[tuple[datetime, str, str]]:
    """Drop bot and blank messages and return the rest oldest first."""
    filtered = [
        (created_at, display_name, content)
        for created_at, is_bot, display_name, content in entries
        if not is_bot and content.strip()
    ]
    filtered.sort(key=lambda entry: entry[0])
    return filtered


def format_messages(entries: list[tuple[datetime, str, str]]) -> list[str]:
    """Format one prompt line per message (JST timestamp, display name, body).

    The body is cut to its first ``MESSAGE_BODY_LIMIT`` characters without an
    ellipsis: prompt lines feed the chunk size math, which counts exact
    characters.
    """
    return [
        f"[{created_at.astimezone(JST).strftime('%Y/%m/%d %H:%M')}] "
        f"{display_name}: {content[:MESSAGE_BODY_LIMIT]}"
        for created_at, display_name, content in entries
    ]


def split_into_chunks(lines: list[str]) -> list[str]:
    """Split prompt lines into chunks of about ``CHUNK_TARGET_CHARS``.

    A line is never cut in half: a chunk is closed once it reaches the
    target length, so the overrun is bounded by a single message.
    """
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for line in lines:
        length += len(line) + (1 if current else 0)
        current.append(line)
        if length >= CHUNK_TARGET_CHARS:
            chunks.append("\n".join(current))
            current = []
            length = 0
    if current:
        chunks.append("\n".join(current))
    return chunks


class GeminiError(Exception):
    """Raised when the Gemini API call or its output cannot be used."""


# Gemini structured output schemas (design doc §8).
EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "topics": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "summary": {"type": "STRING"},
                },
                "required": ["title", "summary"],
            },
        },
        "decisions": {"type": "ARRAY", "items": {"type": "STRING"}},
        "todos": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["topics", "decisions", "todos"],
}

MERGE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "similar": {"type": "BOOLEAN"},
        "topics": EXTRACTION_SCHEMA["properties"]["topics"],
        "decisions": EXTRACTION_SCHEMA["properties"]["decisions"],
        "todos": EXTRACTION_SCHEMA["properties"]["todos"],
    },
    "required": ["similar", "topics", "decisions", "todos"],
}


def has_meeting_log_permission(
    is_administrator: bool,
    member_role_ids: set[int],
    required_role_ids: tuple[int, ...],
) -> bool:
    """Mirror the todo/lecture permission rule for ``/meeting-log``."""
    if is_administrator:
        return True
    if not required_role_ids:
        return False
    return bool(member_role_ids.intersection(required_role_ids))


_GEMINI_COMMON_RULES = (
    "与えられたDiscordの会話から、雑談・冗談・ネタ投稿などの"
    "おふざけは議事録に含めない。\n"
    "決定・進行・作業・予定・依頼など、真面目な話題だけを抽出する。\n"
    "会話中の発言者が誰かの判断材料になるため、やることには"
    "担当者が分かれば含める。\n"
    "出力はXMLではなくJSONで、全体で500文字程度に収める。"
)


def build_single_prompt(messages_text: str, previous_summary: str | None) -> str:
    if previous_summary:
        previous_rules = (
            f"前回の議事録は次の通りです。\n```\n{previous_summary}\n```\n"
            "前回と似た話題の議事録を書くときは similar=true にして、"
            "前回の内容を繰り返さず続きとして書く。\n"
            "違う話題の議事録を書くときは similar=false にする。\n"
        )
    else:
        previous_rules = (
            "previous_summary がないため similar=false を返す。\n"
        )
    return (
        f"{_GEMINI_COMMON_RULES}\n{previous_rules}\n"
        "会話:\n"
        f"{messages_text}"
    )


def build_chunk_prompt(chunk_text: str) -> str:
    return (
        f"{_GEMINI_COMMON_RULES}\n"
        "これは長い会話の一部分(チャンク)である。similar判定はしなくてよい。\n"
        "この部分に含まれる話題だけを抽出する。\n\n"
        "会話:\n"
        f"{chunk_text}"
    )


def build_merge_prompt(
    previous_summary: str | None, chunk_results: list[dict[str, Any]]
) -> str:
    parts = [
        json.dumps(result, ensure_ascii=False) for result in chunk_results
    ]
    extraction_rules = (
        "チャンクごとの抽出結果は重複を統合し、話題を1つにまとめ、"
        "全体で500文字程度に収める。\n"
    )
    if previous_summary:
        previous_rules = (
            f"前回の議事録は次の通りです。\n```\n{previous_summary}\n```\n"
            "前回と似た話題の議事録を書くときは similar=true にして、"
            "前回の内容を繰り返さず続きとして書く。\n"
            "違う話題の議事録を書くときは similar=false にする。\n"
        )
    else:
        previous_rules = (
            "previous_summary がないため similar=false を返す。\n"
        )
    extraction_text = "\n".join(parts)
    return (
        "長い会話をチャンクごとに抽出した結果が次のJSONです。\n"
        f"{extraction_text}\n\n"
        f"{extraction_rules}{previous_rules}"
    )


def parse_gemini_response(data: Any, require_similar: bool) -> dict[str, Any]:
    """Normalize a Gemini JSON payload into the meeting log shape."""
    if not isinstance(data, dict):
        raise GeminiError(
            f"Gemini response is not an object: {type(data).__name__}"
        )
    similar: bool | None = None
    if require_similar or "similar" in data:
        if not isinstance(data.get("similar"), bool):
            raise GeminiError("Gemini response has an invalid similar flag.")
        similar = data["similar"]
    raw_topics = data.get("topics")
    if not isinstance(raw_topics, list):
        raise GeminiError("Gemini response has invalid topics.")
    topics: list[dict[str, str]] = []
    for topic in raw_topics:
        if not isinstance(topic, dict):
            raise GeminiError("Gemini response has an invalid topic entry.")
        title = topic.get("title")
        summary = topic.get("summary")
        if not isinstance(title, str) or not isinstance(summary, str):
            raise GeminiError(
                "Gemini response has an invalid topic entry."
            )
        topics.append({"title": title, "summary": summary})
    parsed: dict[str, Any] = {"similar": similar, "topics": topics}
    for key in ("decisions", "todos"):
        values = data.get(key)
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise GeminiError(f"Gemini response has invalid {key}.")
        parsed[key] = values
    return parsed


def is_empty_extraction(result: dict[str, Any]) -> bool:
    return not (result["topics"] or result["decisions"] or result["todos"])


def build_meeting_log_embed(
    result: dict[str, Any],
    window_start: datetime,
    window_end: datetime,
    guild_id: int | None,
    channel_id: int | None,
    previous_message_id: int | None,
    show_previous_link: bool = True,
) -> discord.Embed:
    """Compose the public meeting log embed (JST times, capped description)."""
    lines = [
        f"対象期間: {window_start.astimezone(JST):%Y/%m/%d %H:%M}"
        f"〜{window_end.astimezone(JST):%Y/%m/%d %H:%M}",
        "",
    ]
    for topic in result["topics"]:
        lines.append(f"### {topic['title']}")
        lines.append(topic["summary"])
        lines.append("")
    lines.append("**決定事項・やること**")
    points = result["decisions"] + result["todos"]
    lines.extend(f"- {point}" for point in points)
    if (
        result.get("similar")
        and show_previous_link
        and previous_message_id is not None
        and guild_id is not None
        and channel_id is not None
    ):
        lines.append(
            f"前回の議事録: "
            f"https://discord.com/channels/{guild_id}/{channel_id}/{previous_message_id}"
        )
    description = truncate("\n".join(lines).strip(), MAX_DESCRIPTION)
    embed = discord.Embed(title="議事録", description=description, color=COLOR_INFO)
    # AIが自動作成した議事録である旨の注記を、本文とは別枠のフッターに表示する。
    embed.set_footer(
        text=(
            "※この議事録はAIによって自動作成されていますので内容に誤りがある可能性があります\n"
            f"※{window_end.astimezone(JST):%Y/%m/%d}時点での情報のため、今後変わる可能性があります"
        )
    )
    return embed


def build_summary_text(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

# 生成に時間がかかるため Todo より長いタイムアウトを使用する。
GEMINI_TIMEOUT_SECONDS = 60.0
# 503 (overloaded) can last longer than a few seconds, so retry with
# exponential backoff (2s, 4s, 8s, 16s) before giving up.
GEMINI_RETRY_ATTEMPTS = 5
GEMINI_RETRY_BASE_SECONDS = 2.0
GEMINI_RETRY_MAX_SECONDS = 30.0


class GeminiClient:
    """HTTP client for the Gemini ``generateContent`` API.

    The API key travels in the ``x-goog-api-key`` header and is never
    logged; failures surface only their HTTP status or exception class name,
    because aiohttp exception messages can embed the request context.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        model: str = "gemini-2.5-flash",
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._model = model

    def update_config(self, *, api_key: str, model: str) -> None:
        """Apply hot-reloaded Gemini credentials/model without logging them."""
        self._api_key = api_key
        self._model = model

    async def generate_json(
        self, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """Run one structured-output generation and return the parsed dict."""
        url = f"{GEMINI_BASE_URL}/models/{self._model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        last_error: GeminiError | None = None
        for attempt in range(1, GEMINI_RETRY_ATTEMPTS + 1):
            try:
                async with self._session.request(
                    "POST",
                    url,
                    json=payload,
                    headers={
                        "x-goog-api-key": self._api_key,
                        "Content-Type": "application/json",
                    },
                    timeout=aiohttp.ClientTimeout(total=GEMINI_TIMEOUT_SECONDS),
                ) as response:
                    text = await response.text()
                    if 200 <= response.status < 300:
                        return self._extract_text(text)
                    if response.status != 429 and response.status < 500:
                        raise GeminiError(
                            f"Gemini API returned HTTP {response.status}."
                        )
                    last_error = GeminiError(
                        f"Gemini API returned HTTP {response.status}."
                    )
            except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
                last_error = GeminiError(
                    f"Gemini API communication failed: {type(exc).__name__}"
                )
            if attempt < GEMINI_RETRY_ATTEMPTS:
                delay = min(
                    GEMINI_RETRY_MAX_SECONDS,
                    GEMINI_RETRY_BASE_SECONDS * (2 ** (attempt - 1)),
                )
                logger.warning(
                    "Gemini API request failed (attempt %s/%s); "
                    "retrying in %.1fs: %s",
                    attempt,
                    GEMINI_RETRY_ATTEMPTS,
                    delay,
                    last_error,
                )
                await asyncio.sleep(delay)
        assert last_error is not None
        raise last_error

    def _extract_text(self, body: str) -> dict[str, Any]:
        try:
            data = json.loads(body)
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise GeminiError(
                f"Gemini API returned an unexpected body: {type(exc).__name__}"
            ) from exc
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise GeminiError(
                f"Gemini API returned invalid JSON: {type(exc).__name__}"
            ) from exc
        if not isinstance(parsed, dict):
            raise GeminiError("Gemini API returned a non-object JSON value.")
        return parsed


async def generate_meeting_log(
    gemini: "GeminiClient",
    lines: list[str],
    previous_summary: str | None,
) -> dict[str, Any]:
    """Generate the final meeting log payload ("similar" always present).

    A single call covers inputs up to the split threshold; longer inputs run
    one extraction call per chunk (in order) plus a final merge call. A
    ``GeminiError`` anywhere propagates: callers discard the partial result
    and leave no DB row or posted embed behind.
    """
    full_text = "\n".join(lines)
    if len(full_text) <= CHUNK_SPLIT_THRESHOLD:
        data = await gemini.generate_json(
            build_single_prompt(full_text, previous_summary), MERGE_SCHEMA
        )
        return parse_gemini_response(data, require_similar=True)
    chunk_results: list[dict[str, Any]] = []
    for chunk in split_into_chunks(lines):
        data = await gemini.generate_json(
            build_chunk_prompt(chunk), EXTRACTION_SCHEMA
        )
        chunk_results.append(
            parse_gemini_response(data, require_similar=False)
        )
    data = await gemini.generate_json(
        build_merge_prompt(previous_summary, chunk_results), MERGE_SCHEMA
    )
    return parse_gemini_response(data, require_similar=True)


_CHANNEL_LOCKS: dict[int, asyncio.Lock] = {}


async def generate_and_post_meeting_log(
    config: Config,
    database: MeetingLogDatabase,
    gemini: GeminiClient,
    *,
    guild_id: int,
    source_channel_id: int,
    source_channel: Any,
    post_channel: Any,
    post_channel_id: int,
    latest: dict[str, Any] | None,
    now: datetime | None = None,
    show_previous_link: bool = True,
) -> str:
    """Generate a meeting log from source_channel and post it.

    'latest' is the newest stored log for the source channel (already
    fetched by the caller under the per-channel lock); None means no
    previous log. The previous-message link in the embed points at
    post_channel_id because that is where prior logs were posted,
    while the stored row keeps source_channel_id so the periodic
    due check and compute_since stay keyed to the source.

    Returns a status string: posted, no_messages, empty,
    gemini_error or post_failed.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    since = compute_since(latest, now, config.meeting_log_window)
    previous_summary = latest["summary"] if latest else None
    previous_message_id = int(latest["message_id"]) if latest else None

    entries: list[tuple[datetime, bool, str, str]] = []
    async for message in source_channel.history(limit=COLLECTION_LIMIT, before=now):
        if message.created_at <= since:
            continue
        entries.append(
            (
                message.created_at,
                message.author.bot,
                message.author.display_name,
                message.content,
            )
        )
    collected = collectable_entries(entries)
    lines = format_messages(collected)
    if not lines:
        return "no_messages"

    try:
        result = await generate_meeting_log(gemini, lines, previous_summary)
    except GeminiError as exc:
        logger.warning("Meeting log generation failed: %s", exc)
        return "gemini_error"
    if is_empty_extraction(result):
        return "empty"

    newest_created_at = collected[-1][0]
    embed = build_meeting_log_embed(
        result,
        since,
        newest_created_at,
        guild_id,
        post_channel_id,
        previous_message_id,
        show_previous_link,
    )
    try:
        sent = await post_channel.send(embed=embed)
    except discord.HTTPException as exc:
        logger.warning(
            "Meeting log post failed: HTTPException status=%s", exc.status
        )
        return "post_failed"
    try:
        await database.record(
            guild_id,
            source_channel_id,
            sent.id,
            build_summary_text(result),
            newest_created_at,
        )
    except psycopg.Error:
        logger.exception("Meeting log record failed")
    return "posted"


def _channel_guild_id(channel: Any) -> int | None:
    guild_id = getattr(channel, "guild_id", None)
    if isinstance(guild_id, int):
        return guild_id
    guild = getattr(channel, "guild", None)
    guild_id = getattr(guild, "id", None)
    return guild_id if isinstance(guild_id, int) else None


class MeetingLogScheduler:
    """Periodically creates meeting logs for the configured sources.

    Each source in RGA_MEETING_LOG_AUTO_SOURCE is processed at the times
    matching RGA_MEETING_LOG_AUTO_CRON (5-field cron in JST). Occurrences
    before scheduler startup are not caught up; the first scheduled time
    after startup triggers the run. Results are posted to
    RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID; when that is unset the run is an
    error (logged, nothing posted) rather than silently posting to the
    source channel. Failed or empty runs are retried no sooner than
    MEETING_LOG_AUTO_RETRY_DELAY later so a broken channel or API does not
    produce a request every tick.
    """

    def __init__(
        self,
        client: discord.Client,
        config: Config,
        database: MeetingLogDatabase,
        gemini: GeminiClient,
    ) -> None:
        self.client = client
        self.config = config
        self.database = database
        self.gemini = gemini
        self._started_at: datetime | None = None
        self._known_sources: set[int] | None = None
        self._last_attempt_at: dict[int, datetime] = {}
        self._last_scheduled_occurrence: dict[int, datetime] = {}

    def start(self) -> None:
        self._started_at = datetime.now(timezone.utc)
        self._known_sources = set(
            self.config.meeting_log_auto_source_channels
        )
        self.auto_loop.start()
        logger.info(
            "Meeting log auto scheduler started: sources=%s; "
            "post_channel=%s; cron=%s",
            self.config.meeting_log_auto_source_channels,
            self.config.meeting_log_auto_post_channel_id,
            self.config.meeting_log_cron.expression,
        )

    @tasks.loop(seconds=MEETING_LOG_TICK_SECONDS)
    async def auto_loop(self) -> None:
        try:
            await self.run_due()
        except Exception:  # keep the loop alive on unexpected errors
            logger.exception("Unexpected error while running meeting log scheduler")

    @auto_loop.before_loop
    async def before_auto_loop(self) -> None:
        await self.client.wait_until_ready()

    async def run_due(
        self, now: datetime | None = None
    ) -> dict[int, str]:
        """Run every due source once and return per-channel statuses."""
        if now is None:
            now = datetime.now(timezone.utc)
        configured_sources = set(self.config.meeting_log_auto_source_channels)
        added_sources = (
            configured_sources - self._known_sources
            if self._known_sources is not None
            else set()
        )
        self._known_sources = configured_sources
        for removed_id in list(self._last_scheduled_occurrence):
            if removed_id not in configured_sources:
                self._last_scheduled_occurrence.pop(removed_id, None)
                self._last_attempt_at.pop(removed_id, None)
        results: dict[int, str] = {}
        for channel_id in self.config.meeting_log_auto_source_channels:
            try:
                results[channel_id] = await self._run_source(
                    channel_id, now, added=channel_id in added_sources
                )
            except Exception:  # keep other sources running
                logger.exception(
                    "Unexpected error while running meeting log for channel %s",
                    channel_id,
                )
                results[channel_id] = "error"
        return results

    def _is_throttled(self, channel_id: int, now: datetime) -> bool:
        last_attempt_at = self._last_attempt_at.get(channel_id)
        return (
            last_attempt_at is not None
            and now - last_attempt_at < MEETING_LOG_AUTO_RETRY_DELAY
        )

    async def _run_source(
        self, channel_id: int, now: datetime, *, added: bool = False
    ) -> str:
        if self._is_throttled(channel_id, now):
            return "throttled"
        previous_occurrence = (
            self.config.meeting_log_cron.previous_occurrence(now)
        )
        last_occurrence = self._last_scheduled_occurrence.get(channel_id)
        if last_occurrence is None:
            # Baseline at scheduler startup: occurrences before startup are not
            # caught up, but one crossed since startup is still due even if the
            # first tick happens after the scheduled minute. A source added by
            # a later config reload starts from the current occurrence instead
            # so enabling it does not trigger an immediate post.
            if added:
                baseline_reference = now
            else:
                baseline_reference = self._started_at or now
            last_occurrence = self.config.meeting_log_cron.previous_occurrence(
                baseline_reference
            )
            self._last_scheduled_occurrence[channel_id] = last_occurrence
        if previous_occurrence <= last_occurrence:
            return "not_due"
        post_channel_id = self.config.meeting_log_auto_post_channel_id
        if post_channel_id is None:
            self._last_attempt_at[channel_id] = now
            logger.error(
                "Meeting log auto run failed: post channel is not "
                "configured (RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID) "
                "channel_id=%s",
                channel_id,
            )
            return "post_channel_unset"
        source_channel = await self._resolve_channel(channel_id)
        if source_channel is None:
            self._last_attempt_at[channel_id] = now
            return "channel_unavailable"
        guild_id = _channel_guild_id(source_channel)
        if guild_id is None:
            self._last_attempt_at[channel_id] = now
            logger.error(
                "Meeting log source channel has no guild: channel_id=%s",
                channel_id,
            )
            return "channel_unavailable"
        lock = _CHANNEL_LOCKS.setdefault(channel_id, asyncio.Lock())
        async with lock:
            try:
                latest = await self.database.latest_log(guild_id, channel_id)
            except psycopg.Error:
                logger.exception(
                    "Meeting log lookup failed: channel_id=%s", channel_id
                )
                self._last_attempt_at[channel_id] = now
                return "lookup_failed"
            self._last_attempt_at[channel_id] = now
            post_channel = await self._resolve_channel(post_channel_id)
            if post_channel is None:
                return "channel_unavailable"
            actual_post_channel_id = getattr(post_channel, "id", post_channel_id)
            if not isinstance(actual_post_channel_id, int):
                actual_post_channel_id = post_channel_id
            status = await generate_and_post_meeting_log(
                self.config,
                self.database,
                self.gemini,
                guild_id=guild_id,
                source_channel_id=channel_id,
                source_channel=source_channel,
                post_channel=post_channel,
                post_channel_id=actual_post_channel_id,
                latest=latest,
                now=now,
                show_previous_link=False,
            )
            if status == "posted":
                self._last_scheduled_occurrence[channel_id] = (
                    previous_occurrence
                )
                self._last_attempt_at.pop(channel_id, None)
            return status

    async def _resolve_channel(self, channel_id: int) -> Any | None:
        try:
            get_channel = getattr(self.client, "get_channel", None)
            channel = (
                get_channel(channel_id) if callable(get_channel) else None
            )
            if channel is None:
                channel = await self.client.fetch_channel(channel_id)
            return channel
        except discord.HTTPException as exc:
            logger.error(
                "Meeting log channel unavailable: channel_id=%s status=%s",
                channel_id,
                getattr(exc, "status", type(exc).__name__),
            )
            return None


def build_meeting_log_command(
    config: Config,
    database: MeetingLogDatabase | None,
    gemini: GeminiClient | None,
) -> app_commands.Command:
    async def _handle(interaction: discord.Interaction) -> None:
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                embed=error_embed("このコマンドはサーバー内でのみ実行できます。"),
                ephemeral=True,
            )
            return
        member_role_ids = {role.id for role in interaction.user.roles}
        if not has_meeting_log_permission(
            interaction.user.guild_permissions.administrator,
            member_role_ids,
            config.meeting_log_role_ids,
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "議事録を作成する権限がありません。運営に確認してください。"
                ),
                ephemeral=True,
            )
            return
        if database is None or gemini is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "議事録機能が有効になっていません。"
                    "`RGA_GEMINI_API_KEY` を設定してください。"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        channel = interaction.channel
        channel_id = interaction.channel_id
        assert channel_id is not None
        if channel is None:
            await interaction.followup.send(
                embed=error_embed("実行チャンネルの履歴を取得できませんでした。"),
                ephemeral=True,
            )
            return
        lock = _CHANNEL_LOCKS.setdefault(channel_id, asyncio.Lock())
        async with lock:
            await _generate_and_post(interaction, database, gemini)

    async def _generate_and_post(
        interaction: discord.Interaction,
        database: MeetingLogDatabase,
        gemini: GeminiClient,
    ) -> None:
        guild_id = interaction.guild_id
        channel_id = interaction.channel_id
        channel = interaction.channel
        assert channel_id is not None
        assert channel is not None
        try:
            latest = await database.latest_log(guild_id, channel_id)
        except psycopg.Error:
            logger.exception("Meeting log lookup failed")
            await interaction.followup.send(
                embed=error_embed(
                    "議事録の作成に失敗しました。しばらくしてからもう一度お試しください。"
                ),
                ephemeral=True,
            )
            return
        status = await generate_and_post_meeting_log(
            config,
            database,
            gemini,
            guild_id=guild_id,
            source_channel_id=channel_id,
            source_channel=channel,
            post_channel=channel,
            post_channel_id=channel_id,
            latest=latest,
        )
        if status == "posted":
            # The interaction was deferred with thinking=True but the result
            # is posted publicly via channel.send; delete the ephemeral
            # "thinking" response so the spinner does not linger until the
            # interaction times out.
            try:
                await interaction.delete_original_response()
            except discord.HTTPException as exc:
                logger.warning(
                    "Failed to delete the meeting log thinking response: "
                    "HTTPException status=%s",
                    exc.status,
                )
            return
        error_messages = {
            "no_messages": "対象となるメッセージがありません。",
            "empty": "真面目な話題が見つかりませんでした。",
            "post_failed": "議事録の投稿に失敗しました。",
        }
        message = error_messages.get(
            status,
            "議事録の作成に失敗しました。しばらくしてからもう一度お試しください。",
        )
        await interaction.followup.send(
            embed=error_embed(message),
            ephemeral=True,
        )

    window_hours = int(config.meeting_log_window.total_seconds() // 3600)
    window_description = f"過去{window_hours}時間の会話から議事録を作成します(運営用)。"

    if config.meeting_log_role_ids:

        @app_commands.command(
            name="meeting-log",
            description=window_description,
        )
        async def meeting_log(interaction: discord.Interaction) -> None:
            await _handle(interaction)

    else:

        @app_commands.default_permissions(administrator=True)
        @app_commands.command(
            name="meeting-log",
            description=window_description,
        )
        async def meeting_log(interaction: discord.Interaction) -> None:
            await _handle(interaction)

    return meeting_log
