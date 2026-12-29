"""TodoTodo (共有TODOアプリ) 連携 (Phase 5).

REST API (Hono + Neon + Vercel) をサーバー側から操作するクライアント、
申請画像検知時のTODO自動登録ループ、決着 slash コマンドを提供する。

認可はリストごとのトークン (``RGA_TODO_LIST_TOKEN``) のみで行われるため、
トークンはログやチャット・エラーメッセージに出力しない。Base URL も
トークンを含む完全な URL を絶対にログへ出さないこと。
"""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import aiohttp
import discord
import psycopg
from aiohttp import web
from discord import app_commands
from discord.ext import tasks

from config import Config
from database import TodoDatabase
from embeds import (
    COLOR_ERROR,
    COLOR_INFO,
    MAX_FIELD_VALUE,
    error_embed,
    success_embed,
    truncate,
)

logger = logging.getLogger("rga_assistant")

# Bot がリストに参加するときのメンバー名 (操作者帰属の明示に使う)。
ASSISTANT_NAME = "RGA Assistant"

# リストに居ない担当者ID (削除済みメンバーなど) の表示名。
ASSIGNEE_UNKNOWN_NAME = "不明なメンバー"

# API の入力上限 (仕様: title 120字 / description・メモ 2000字)。
TODO_MAX_TITLE_LENGTH = 120
TODO_MAX_DESCRIPTION_LENGTH = 2000
TODO_MAX_MEMO_LENGTH = 2000
TODO_TIMEOUT_SECONDS = 15.0

# 5xx・通信エラーに対する指数バックオフ再試行 (仕様: 5xx は数回だけ再試行してよい)。
TODO_RETRY_ATTEMPTS = 3
TODO_RETRY_BASE_SECONDS = 1.0
TODO_RETRY_MAX_SECONDS = 8.0

# TODO自動登録の再試行ループ間隔 (秒)。
TODO_TICK_SECONDS = 60
TODO_RETRY_SECONDS = 60.0

# 期限リマインドのチェックループ間隔 (秒)。
TODO_REMIND_TICK_SECONDS = 60

# Webhook未設定時の代替: 新規TODO検知ポーリング間隔 (秒)。
TODO_NEW_TODO_POLL_SECONDS = 30 * 60

# `/todo link` の入力候補用にメンバー一覧をキャッシュする秒数。
TODO_USERS_CACHE_SECONDS = 30.0

# Discord ユーザーID (snowflake) の形式。Todo 側の検証と同じ 17〜19 桁。
_DISCORD_USER_ID_PATTERN = re.compile(r"^[0-9]{17,19}$")
_DISCORD_USER_ID_MAX = (1 << 63) - 1

# Bot 内の JST 固定 (main.py と同じ扱い)。
JST = timezone(timedelta(hours=9), name="JST")

DECISION_APPROVAL = "approval"
DECISION_REJECT = "reject"


class TodoTodoError(Exception):
    """Raised when the TodoTodo API cannot complete an operation."""


def has_todo_permission(
    is_administrator: bool,
    member_role_ids: set[int],
    required_role_ids: tuple[int, ...],
) -> bool:
    """Mirror the lecture permission rule for the TodoTodo commands."""
    if is_administrator:
        return True
    if not required_role_ids:
        return False
    return bool(member_role_ids.intersection(required_role_ids))


def count_todo_holders(
    member_role_ids: Iterable[tuple[int, set[int]]],
    required_role_ids: tuple[int, ...],
    excluded_user_ids: tuple[int, ...] = (),
) -> int:
    """Count distinct users holding at least one required role.

    Excluded users (``RGA_TODO_EXCLUDED_USER_IDS``) do not count toward the
    denominator of the decision threshold.
    """
    excluded = set(excluded_user_ids)
    required = set(required_role_ids)
    count = 0
    for user_id, role_ids in member_role_ids:
        if user_id in excluded:
            continue
        if role_ids.intersection(required):
            count += 1
    return count


def decide_threshold(holders: int) -> int:
    """Return the majority threshold (ceil of holders / 2).

    With no known holders the threshold stays at 1 so a single decision can
    still settle the TODO (safe side).
    """
    if holders <= 0:
        return 1
    return (holders + 1) // 2


def find_decide_channel(
    ticket_category_id: int | None,
    decide_channels: tuple[tuple[int, int], ...],
) -> int | None:
    """Return the decide channel mapped for the ticket's category, if any."""
    if ticket_category_id is None:
        return None
    return dict(decide_channels).get(ticket_category_id)


def resolve_assignee_names(payload: Any, assignee_ids: Any) -> list[str]:
    """Map ``assigneeIds`` to display names using the payload's ``users``.

    ``users`` is accepted as either a list of ``{id, name}`` dicts (the TodoTodo
    list response) or an id-keyed mapping. Unknown IDs are shown as
    ``ASSIGNEE_UNKNOWN_NAME``, matching the TodoTodo UI.
    """
    users = (payload or {}).get("users")
    name_by_id: dict[str, str] = {}
    if isinstance(users, list):
        for user in users:
            if (
                isinstance(user, dict)
                and user.get("id")
                and user.get("name")
            ):
                name_by_id[str(user["id"])] = str(user["name"])
    elif isinstance(users, dict):
        for user_id, user in users.items():
            if isinstance(user, dict) and user.get("name"):
                name_by_id[str(user.get("id") or user_id)] = str(user["name"])
            elif isinstance(user, str) and user:
                name_by_id[str(user_id)] = user
    if not isinstance(assignee_ids, list):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for raw_id in assignee_ids:
        assignee_id = str(raw_id or "").strip()
        if not assignee_id or assignee_id in seen:
            continue
        seen.add(assignee_id)
        names.append(name_by_id.get(assignee_id, ASSIGNEE_UNKNOWN_NAME))
    return names


def parse_discord_user_id(value: Any) -> int | None:
    """Return a validated Discord user ID (snowflake) as int, or None."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not _DISCORD_USER_ID_PATTERN.match(text):
        return None
    discord_id = int(text)
    if discord_id > _DISCORD_USER_ID_MAX:
        return None
    return discord_id


def resolve_assignment_mentions(
    users: Any,
    assignee_ids: Any,
    actor_user_id: Any = None,
) -> list[int]:
    """Resolve newly assigned Todo users to Discord user IDs to mention.

    ``users`` is the webhook's ``users`` list (``{id, name, discordUserId}``).
    Members without a linked Discord user ID are skipped. When
    ``actor_user_id`` is given, the actor's own Discord account is skipped so
    assigning a TODO to yourself during an update never mentions you. New
    TODO announcements pass ``None`` so the creator is mentioned too when
    assigned. Callers pass only newly added assignee IDs on updates so members
    who were already assigned (and mentioned before) are not mentioned again.
    """
    if not isinstance(assignee_ids, list) or not assignee_ids:
        return []
    discord_by_user_id: dict[str, int | None] = {}
    actor_key = str(actor_user_id or "").strip()
    actor_discord_id: int | None = None
    if isinstance(users, list):
        for user in users:
            if not isinstance(user, dict):
                continue
            user_id = str(user.get("id") or "").strip()
            if not user_id:
                continue
            discord_id = parse_discord_user_id(user.get("discordUserId"))
            discord_by_user_id[user_id] = discord_id
            if actor_key and user_id == actor_key:
                actor_discord_id = discord_id
    mentions: list[int] = []
    for raw_id in assignee_ids:
        user_id = str(raw_id or "").strip()
        if not user_id:
            continue
        discord_id = discord_by_user_id.get(user_id)
        if discord_id is None or discord_id == actor_discord_id:
            continue
        if discord_id not in mentions:
            mentions.append(discord_id)
    return mentions


def find_todo_user(users: Any, query: str) -> dict[str, Any] | None:
    """Resolve a Todo member by id first, then by exact name."""
    key = (query or "").strip()
    if not key or not isinstance(users, list):
        return None
    members = [
        user
        for user in users
        if isinstance(user, dict) and str(user.get("id") or "").strip()
    ]
    for user in members:
        if str(user.get("id")).strip() == key:
            return user
    for user in members:
        if str(user.get("name") or "") == key:
            return user
    return None


def collect_deadline_reminders(
    payload: Any,
    now: datetime,
) -> list[dict[str, Any]]:
    """Pick the unfinished todos needing a deadline reminder.

    A todo qualifies when it is not ``done`` and has a ``deadline`` whose
    date (JST) is either tomorrow (reminder one day ahead) or already past
    (overdue). Todos without a deadline and malformed dates are skipped.
    ``now`` must be timezone-aware; comparisons use the JST date.
    """
    todos = (payload or {}).get("todos") or []
    today = now.astimezone(JST).date()
    tomorrow = today + timedelta(days=1)
    items: list[dict[str, Any]] = []
    for todo in todos:
        if not isinstance(todo, dict) or todo.get("status") == "done":
            continue
        raw_deadline = todo.get("deadline")
        if not raw_deadline:
            continue
        try:
            deadline = datetime.fromisoformat(
                str(raw_deadline).replace("Z", "+00:00")
            )
        except ValueError:
            continue
        deadline_jst = deadline.astimezone(JST)
        due_date = deadline_jst.date()
        if due_date == tomorrow:
            reason = "期限前日"
        elif due_date < today:
            reason = f"期限切れ（{(today - due_date).days}日超過）"
        else:
            continue
        items.append(
            {
                "id": todo.get("id"),
                "title": todo.get("title") or "",
                "description": todo.get("description") or "",
                "deadline": deadline_jst,
                "status": todo.get("status") or "",
                "reason": reason,
                "assignees": resolve_assignee_names(
                    payload, todo.get("assigneeIds")
                ),
            }
        )
    return items


def build_todo_remind_embed(items: list[dict[str, Any]]) -> discord.Embed:
    """Build the daily deadline reminder embed from collected items."""
    embed = discord.Embed(
        title="トドTODO 期限リマインド",
        description=(
            "期限の1日前または期限切れの未決着TODOがあります。"
            "決着用チャンネルで `/todo decide` を実行してください。"
        ),
        color=COLOR_INFO,
    )
    for item in items:
        link = truncate(item.get("description") or "", MAX_FIELD_VALUE)
        assignees = ", ".join(item.get("assignees") or []) or "なし"
        value = (
            f"期限: {item['deadline'].strftime('%Y/%m/%d %H:%M')} (JST)\n"
            f"担当者: {assignees}\n"
            f"状態: {item['reason']}\n{link}"
        )
        embed.add_field(
            name=truncate(item.get("title") or "(無題)", 100),
            value=truncate(value, MAX_FIELD_VALUE),
            inline=False,
        )
    return embed


def build_new_todo_embed(todos: list[dict[str, Any]]) -> discord.Embed:
    """Build the embed announcing newly created TodoTodo items."""
    embed = discord.Embed(
        title="トドTODO 新規TODO",
        description="トドTODO側で新しいTODOが登録されました。",
        color=COLOR_INFO,
    )
    for todo in todos[:25]:
        link = truncate(todo.get("description") or "", MAX_FIELD_VALUE) or "-"
        embed.add_field(
            name=truncate(todo.get("title") or "(無題)", 100),
            value=link,
            inline=False,
        )
    return embed


_TODO_UPDATE_LABELS = {
    "title": "タイトル",
    "description": "詳細",
    "deadline": "期限",
    "status": "状態",
    "priority": "優先度",
    "assignee": "担当者",
    "tags": "タグ",
}
_TODO_STATUS_LABELS = {"todo": "未着手", "doing": "進行中", "done": "完了"}
_TODO_PRIORITY_LABELS = {"high": "高", "medium": "中", "low": "低"}


def format_todo_update_value(field: str, value: Any) -> str:
    """Format one webhook change value for the update embed."""
    if value is None or value == "":
        return "なし"
    text = str(value)
    if field == "status":
        return _TODO_STATUS_LABELS.get(text, text)
    if field == "priority":
        return _TODO_PRIORITY_LABELS.get(text, text)
    if field == "deadline":
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return text
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(JST).strftime("%Y/%m/%d %H:%M")
    return " ".join(text.split())


def build_todo_update_embed(
    todo: dict[str, Any], changes: list[Any]
) -> discord.Embed:
    """Build the embed announcing edits to one TodoTodo item."""
    embed = discord.Embed(
        title="トドTODO 更新",
        description="トドTODO側でTODOが編集されました。",
        color=COLOR_INFO,
    )
    lines: list[str] = []
    for change in changes:
        if not isinstance(change, dict):
            continue
        field = str(change.get("field") or "")
        label = _TODO_UPDATE_LABELS.get(field, field or "変更")
        before = format_todo_update_value(field, change.get("before"))
        after = format_todo_update_value(field, change.get("after"))
        lines.append(f"{label}: {before} → {after}")
    embed.add_field(
        name=truncate(todo.get("title") or "(無題)", 100),
        value=truncate("\n".join(lines) or "編集されました。", MAX_FIELD_VALUE),
        inline=False,
    )
    return embed


def build_ops_mention(config: Config) -> str | None:
    """Return the operations mention string (role preferred), if configured."""
    if config.operations_mention_role_id is not None:
        return f"<@&{config.operations_mention_role_id}>"
    if config.operations_mention_user_id is not None:
        return f"<@{config.operations_mention_user_id}>"
    return None


def build_todo_title(channel_name: str) -> str:
    """Build the TodoTodo title from the ticket channel name."""
    return truncate(channel_name, TODO_MAX_TITLE_LENGTH)


def build_todo_description(guild_id: int | str, channel_id: int | str) -> str:
    """Build the TodoTodo description pointing back to the ticket channel."""
    return f"チケット: https://discord.com/channels/{guild_id}/{channel_id}"


def _decision_label(decision: str) -> str:
    return "承認" if decision == DECISION_APPROVAL else "却下"


def build_decide_memo(
    decision: str,
    judge_count: int | str,
    executor_name: str,
    executor_id: int,
    previous_decision: str | None = None,
) -> str:
    """Build the memo appended to the TodoTodo item on a decide command.

    When the executor changes their earlier decision, the memo records the
    change (e.g. ``却下から承認に変更``) instead of a plain decision.
    ``judge_count`` may be a ``2/3`` style string in threshold mode.
    """
    label = _decision_label(decision)
    if previous_decision is not None and previous_decision != decision:
        head = f"{_decision_label(previous_decision)}から{label}に変更"
    else:
        head = label
    memo = f"{head}｜判断人数: {judge_count}名｜実行者: {executor_name} (ID: {executor_id})"
    return truncate(memo, TODO_MAX_MEMO_LENGTH)


def build_todo_registration_failure_embed(
    channel_id: str,
    guild_id: str,
    attempts: int,
    error: str,
) -> discord.Embed:
    embed = discord.Embed(title="トドTODO登録失敗", color=COLOR_ERROR)
    embed.add_field(
        name="チケット",
        value=f"https://discord.com/channels/{guild_id}/{channel_id}",
        inline=False,
    )
    embed.add_field(name="試行回数", value=str(attempts), inline=True)
    embed.add_field(
        name="理由", value=truncate(error, MAX_FIELD_VALUE) or "-", inline=False
    )
    return embed


class TodoTodoClient:
    """HTTP client for the TodoTodo REST API.

    Only the safe operations required by the bot are implemented (list read,
    member join, TODO creation, TODO update, memo append). Dangerous
    endpoints (list deletion, member deletion, TODO deletion) are
    intentionally not wrapped.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        list_token: str,
    ) -> None:
        self._session = session
        self._base_url = base_url.strip().rstrip("/")
        self._list_token = list_token
        self.assistant_user_id: str | None = None
        self._users_cache: tuple[float, list[dict[str, Any]]] | None = None

    async def ensure_assistant_member(self) -> str:
        """Make sure ``RGA Assistant`` is a list member and return its id."""
        data = await self._request("GET", "")
        for user in (data or {}).get("users") or []:
            if user.get("name") == ASSISTANT_NAME and user.get("id"):
                self.assistant_user_id = user["id"]
                return self.assistant_user_id
        joined = await self._request("POST", "/join", {"name": ASSISTANT_NAME})
        user_id = (joined or {}).get("userId")
        if not user_id:
            raise TodoTodoError("TodoTodo API returned no userId after joining.")
        self.assistant_user_id = user_id
        self._users_cache = None
        return user_id

    async def list_users(self, use_cache: bool = False) -> list[dict[str, Any]]:
        """Fetch list members. ``use_cache`` is for command autocomplete."""
        now = time.monotonic()
        if (
            use_cache
            and self._users_cache is not None
            and now - self._users_cache[0] < TODO_USERS_CACHE_SECONDS
        ):
            return self._users_cache[1]
        data = await self._request("GET", "")
        users = [
            user
            for user in (data or {}).get("users") or []
            if isinstance(user, dict)
        ]
        self._users_cache = (now, users)
        return users

    async def set_user_discord_id(
        self,
        user_id: str,
        discord_user_id: str | None,
    ) -> dict[str, Any]:
        """Link (or unlink with ``None``) a Discord user to a Todo member."""
        payload: dict[str, Any] = {"discordUserId": discord_user_id}
        if self.assistant_user_id is not None:
            payload["userId"] = self.assistant_user_id
        data = await self._request(
            "PATCH", f"/users/{quote(user_id, safe='')}", payload
        )
        self._users_cache = None
        return data if isinstance(data, dict) else {}

    async def create_todo(self, title: str, description: str = "") -> str:
        """Create a TODO item and return its id."""
        payload: dict[str, Any] = {
            "title": truncate(title, TODO_MAX_TITLE_LENGTH),
            "status": "todo",
            "priority": "medium",
            "description": truncate(description, TODO_MAX_DESCRIPTION_LENGTH),
            "assigneeIds": (
                [self.assistant_user_id] if self.assistant_user_id is not None else []
            ),
        }
        if self.assistant_user_id is not None:
            payload["userId"] = self.assistant_user_id
        data = await self._request("POST", "/todos", payload)
        todo_id = (data or {}).get("id")
        if not todo_id:
            raise TodoTodoError("TodoTodo API returned no todo id.")
        return todo_id

    async def fetch_todo(self, todo_id: str) -> dict[str, Any] | None:
        """Fetch one TODO item by id, or None if not found."""
        try:
            data = await self._request("GET", f"/todos/{todo_id}")
        except TodoTodoError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise
        if not isinstance(data, dict):
            return None
        # Some APIs wrap the item in {"todo": ...} or return it directly.
        todo = data.get("todo")
        if isinstance(todo, dict):
            return todo
        return data if data.get("id") else None

    async def complete_todo(self, todo_id: str) -> None:
        """Update one TODO item to ``status=done`` (partial update)."""
        payload: dict[str, Any] = {"status": "done"}
        if self.assistant_user_id is not None:
            payload["userId"] = self.assistant_user_id
        await self._request("PATCH", f"/todos/{todo_id}", payload)

    async def add_memo(self, todo_id: str, memo: str) -> None:
        """Append one memo to a TODO item (memos are append-only)."""
        payload: dict[str, Any] = {"body": truncate(memo, TODO_MAX_MEMO_LENGTH)}
        if self.assistant_user_id is not None:
            payload["userId"] = self.assistant_user_id
        await self._request("POST", f"/todos/{todo_id}/memos", payload)

    async def list_todos(self, remind_as_of: str | None = None) -> Any:
        """Fetch the list payload (todos included) from the API.

        When ``remind_as_of`` (YYYY-MM-DD, JST) is given, the API filters to
        non-done todos whose JST deadline is ``remind_as_of + 1 day`` or before
        ``remind_as_of`` (tomorrow/overdue). ``users`` remain unfiltered.
        """
        path = ""
        if remind_as_of is not None:
            path = f"?remind_as_of={remind_as_of}"
        return await self._request("GET", path)

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """Send one request, retrying 5xx and network errors with backoff.

        The URL contains the list token, so neither the URL nor raw
        ``aiohttp`` exception messages (which embed the URL) may be logged
        or stored; only the HTTP status or the exception class name is kept.
        """
        url = f"{self._base_url}/api/lists/{self._list_token}{path}"
        last_error: TodoTodoError | None = None
        for attempt in range(1, TODO_RETRY_ATTEMPTS + 1):
            try:
                async with self._session.request(
                    method,
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=TODO_TIMEOUT_SECONDS),
                ) as response:
                    text = await response.text()
                    if 200 <= response.status < 300:
                        if not text:
                            return None
                        try:
                            return json.loads(text)
                        except ValueError as exc:
                            raise TodoTodoError(
                                f"TodoTodo API returned invalid JSON: "
                                f"{type(exc).__name__}"
                            ) from exc
                    if response.status < 500:
                        detail = text[:200].replace("\n", " ") if text else ""
                        raise TodoTodoError(
                            f"TodoTodo API returned HTTP {response.status}."
                            + (f" body={detail}" if detail else "")
                        )
                    last_error = TodoTodoError(
                        f"TodoTodo API returned HTTP {response.status}."
                    )
            except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
                last_error = TodoTodoError(
                    f"TodoTodo API communication failed: {type(exc).__name__}"
                )
            if attempt < TODO_RETRY_ATTEMPTS:
                delay = min(
                    TODO_RETRY_MAX_SECONDS,
                    TODO_RETRY_BASE_SECONDS * (2 ** (attempt - 1)),
                )
                logger.warning(
                    "TodoTodo API request failed (attempt %s/%s); "
                    "retrying in %.1fs",
                    attempt,
                    TODO_RETRY_ATTEMPTS,
                    delay,
                )
                await asyncio.sleep(delay)
        assert last_error is not None
        raise last_error


class TodoCommands(app_commands.Group):
    """Slash commands under ``/todo`` (Phase 5: TodoTodo integration)."""

    def __init__(
        self,
        config: Config,
        database: TodoDatabase | None,
        client: TodoTodoClient | None,
    ) -> None:
        super().__init__(
            name="todo",
            description="トドTODO連携の操作を行います。",
        )
        self.config = config
        self.database = database
        self.client = client

    async def _ensure_permission(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                embed=error_embed("このコマンドはサーバー内でのみ実行できます。"),
                ephemeral=True,
            )
            return False
        if member.id in self.config.todo_excluded_user_ids:
            await interaction.response.send_message(
                embed=error_embed(
                    "あなたはTODO判断の対象から除外されています。運営に確認してください。"
                ),
                ephemeral=True,
            )
            return False
        if has_todo_permission(
            member.guild_permissions.administrator,
            {role.id for role in member.roles},
            self.config.todo_role_ids,
        ):
            return True
        await interaction.response.send_message(
            embed=error_embed(
                "TODOを操作する権限がありません。運営に確認してください。"
            ),
            ephemeral=True,
        )
        return False

    def _decide_channel_error(
        self,
        interaction: discord.Interaction,
        ticket: discord.TextChannel,
    ) -> str | None:
        """Return the error message when the decide channel is wrong.

        ``/todo decide`` runs only from the per-category channel configured in
        ``RGA_TODO_DECIDE_CHANNELS``, never inside the ticket itself, so
        concurrent applications stay isolated.
        """
        if not self.config.todo_decide_channels:
            return (
                "`/todo decide` 用のチャンネルが設定されていません。"
                "`.setting` の `RGA_TODO_DECIDE_CHANNELS` を設定してください。"
            )
        decide_channel_id = find_decide_channel(
            ticket.category_id, self.config.todo_decide_channels
        )
        if decide_channel_id is None:
            return (
                "このチケットのカテゴリには `/todo decide` 用のチャンネルが"
                "設定されていません。設定を確認してください。"
            )
        if decide_channel_id != interaction.channel_id:
            return (
                f"このチケットの決着は <#{decide_channel_id}> で行ってください。"
            )
        if decide_channel_id == ticket.id:
            return "チケットチャンネルと決着用チャンネルが同じです。設定を確認してください。"
        return None

    @app_commands.command(
        name="decide",
        description="チケットのTODOを決着させます（statusをdoneに更新し、メモを追記します）。",
    )
    @app_commands.describe(
        decision="決着の種類（承認／却下）",
        ticket="決着する申請のチケットチャンネル",
    )
    @app_commands.choices(
        decision=[
            app_commands.Choice(name="承認", value=DECISION_APPROVAL),
            app_commands.Choice(name="却下", value=DECISION_REJECT),
        ],
    )
    async def decide(
        self,
        interaction: discord.Interaction,
        decision: app_commands.Choice[str],
        ticket: discord.TextChannel,
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        if self.database is None or self.client is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "トドTODO連携が有効になっていません。"
                    "`RGA_TODO_BASE_URL` と `RGA_TODO_LIST_TOKEN` を "
                    "`.env` に設定してください。"
                ),
                ephemeral=True,
            )
            return
        decide_error = self._decide_channel_error(interaction, ticket)
        if decide_error is not None:
            await interaction.response.send_message(
                embed=error_embed(decide_error),
                ephemeral=True,
            )
            return

        channel_id = str(ticket.id)
        try:
            row = await self.database.get_todo(channel_id)
        except psycopg.Error:
            logger.exception("Failed to load TodoTodo item for %s", channel_id)
            await interaction.response.send_message(
                embed=error_embed("TODO情報の取得に失敗しました。ログを確認してください。"),
                ephemeral=True,
            )
            return
        if row is None or not row.get("todo_id"):
            embed = error_embed(
                "指定されたチケットにはトドTODOのTODOが登録されていないか、"
                "登録処理が完了していません。"
            )
            embed.add_field(
                name="チケット", value=f"<#{ticket.id}>", inline=True
            )
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )
            return

        label = _decision_label(decision.value)
        try:
            previous, judge_count = await self.database.get_decision(
                channel_id, interaction.user.id
            )
        except psycopg.Error:
            logger.exception("Failed to load TODO decision for %s", channel_id)
            await interaction.response.send_message(
                embed=error_embed("TODO情報の取得に失敗しました。ログを確認してください。"),
                ephemeral=True,
            )
            return

        if previous == decision.value:
            # Same decision recorded again: nothing changes on the TodoTodo side.
            embed = discord.Embed(
                title="もう判定しました",
                description=f"{label}はすでに記録されています。",
                color=COLOR_INFO,
            )
            embed.add_field(
                name="チケット", value=f"<#{ticket.id}>", inline=True
            )
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        # Threshold mode is active only when decide roles are configured;
        # without them the first decision settles the TODO as before.
        threshold: int | None = None
        guild = interaction.guild
        if self.config.todo_role_ids and guild is not None:
            holders = count_todo_holders(
                ((m.id, {r.id for r in m.roles}) for m in guild.members if not m.bot),
                self.config.todo_role_ids,
                self.config.todo_excluded_user_ids,
            )
            threshold = decide_threshold(holders)

        # The API calls below include retries and can take several seconds.
        await interaction.response.defer(thinking=True)
        try:
            judge_count = await self.database.record_decision(
                channel_id, str(interaction.user.id), decision.value
            )
            tallies = await self.database.decision_tallies(channel_id)
            already_decided = bool(row.get("decided"))
            settle = False
            if not already_decided:
                if threshold is None:
                    settle = True
                else:
                    settle = max(
                        tallies.get(DECISION_APPROVAL, 0),
                        tallies.get(DECISION_REJECT, 0),
                    ) >= threshold
                if settle:
                    await self.client.complete_todo(row["todo_id"])
                    await self.database.mark_todo_decided(channel_id)
            memo = build_decide_memo(
                decision.value,
                f"{judge_count}/{threshold}" if threshold is not None else judge_count,
                interaction.user.display_name,
                interaction.user.id,
                previous_decision=previous,
            )
            await self.client.add_memo(row["todo_id"], memo)
        except TodoTodoError as exc:
            logger.error("Failed to update TodoTodo item %s: %s", channel_id, exc)
            await interaction.followup.send(
                embed=error_embed(
                    "トドTODOの更新に失敗しました。しばらくしてからもう一度お試しください。"
                ),
                ephemeral=True,
            )
            return
        except psycopg.Error:
            logger.exception("Failed to record TODO decision for %s", channel_id)
            await interaction.followup.send(
                embed=error_embed("判断の記録に失敗しました。ログを確認してください。"),
                ephemeral=True,
            )
            return

        if settle:
            tail = "トドTODOのTODOを決着させ、メモを追記しました。"
        elif already_decided:
            tail = "TODOはすでに決着済みのため、メモのみ追記しました。"
        else:
            tail = "判断人数がしきい値に達していないため、TODOはまだ決着していません。"
        if previous is None:
            title = f"{label}を記録しました"
            description = tail
        else:
            title = "判断を変更しました"
            description = f"{_decision_label(previous)}から{label}へ変更し、{tail}"
        if threshold is not None:
            progress = f"判断人数: {judge_count}/{threshold}名"
        else:
            progress = f"判断人数: {judge_count}名"
        embed = success_embed(title, f"{description}\n{progress}")
        embed.add_field(
            name="チケット", value=f"<#{ticket.id}>", inline=True
        )
        embed.add_field(
            name="TODOステータス",
            value="done" if (settle or already_decided) else "todo",
            inline=True,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(
        name="mention",
        description="TODO関連の通知（期限リマインド・新規TODO）のメンションを切り替えます。",
    )
    @app_commands.describe(state="メンションの有効・無効")
    @app_commands.choices(
        state=[
            app_commands.Choice(name="オン（メンションあり）", value="on"),
            app_commands.Choice(name="オフ（メンションなし）", value="off"),
        ],
    )
    async def mention(
        self,
        interaction: discord.Interaction,
        state: app_commands.Choice[str],
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        if self.database is None or self.client is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "トドTODO連携が有効になっていません。"
                    "`RGA_TODO_BASE_URL` と `RGA_TODO_LIST_TOKEN` を "
                    "`.env` に設定してください。"
                ),
                ephemeral=True,
            )
            return
        enabled = state.value == "on"
        try:
            await self.database.set_mention_enabled(enabled)
        except psycopg.Error:
            logger.exception("Failed to store the mention toggle")
            await interaction.response.send_message(
                embed=error_embed(
                    "設定の保存に失敗しました。ログを確認してください。"
                ),
                ephemeral=True,
            )
            return
        if enabled:
            embed = success_embed(
                "メンションをオンにしました",
                "期限リマインドと新規TODOの通知に運営メンションが付きます。",
            )
        else:
            embed = success_embed(
                "メンションをオフにしました",
                "期限リマインドと新規TODOの通知にメンションは付きません。",
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _link_todo_user_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Suggest Todo members for ``/todo link`` and ``/todo unlink``."""
        if self.client is None:
            return []
        try:
            users = await self.client.list_users(use_cache=True)
        except TodoTodoError:
            return []
        needle = (current or "").strip().casefold()
        choices: list[app_commands.Choice[str]] = []
        for user in users:
            user_id = str(user.get("id") or "").strip()
            name = str(user.get("name") or "").strip()
            if not user_id or not name:
                continue
            if needle and needle not in name.casefold():
                continue
            choices.append(
                app_commands.Choice(name=truncate(name, 100), value=user_id)
            )
            if len(choices) >= 25:
                break
        return choices

    async def _ensure_todo_client(
        self, interaction: discord.Interaction
    ) -> TodoTodoClient | None:
        if self.client is None:
            await interaction.response.send_message(
                embed=error_embed(
                    "トドTODO連携が有効になっていません。"
                    "`RGA_TODO_BASE_URL` と `RGA_TODO_LIST_TOKEN` を "
                    "`.env` に設定してください。"
                ),
                ephemeral=True,
            )
            return None
        return self.client

    async def _resolve_todo_user(
        self, interaction: discord.Interaction, query: str
    ) -> dict[str, Any] | None:
        assert self.client is not None
        try:
            users = await self.client.list_users()
        except TodoTodoError as exc:
            logger.error("Failed to load TodoTodo members: %s", exc)
            await interaction.response.send_message(
                embed=error_embed(
                    "トドTODOのメンバー一覧を取得できませんでした。"
                    "しばらくしてからもう一度お試しください。"
                ),
                ephemeral=True,
            )
            return None
        user = find_todo_user(users, query)
        if user is None:
            await interaction.response.send_message(
                embed=error_embed(
                    f"Todoユーザー「{truncate(query, 100)}」が見つかりません。"
                ),
                ephemeral=True,
            )
        return user

    @app_commands.command(
        name="link",
        description="TodoユーザーとDiscordユーザーを紐付けます。",
    )
    @app_commands.describe(
        todo_user="紐付けるTodoユーザー（名前または候補から選択）",
        discord_user="紐付けるDiscordユーザー（省略時は自分）",
    )
    @app_commands.autocomplete(todo_user=_link_todo_user_autocomplete)
    async def link(
        self,
        interaction: discord.Interaction,
        todo_user: str,
        discord_user: discord.User | None = None,
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        client = await self._ensure_todo_client(interaction)
        if client is None:
            return
        target = await self._resolve_todo_user(interaction, todo_user)
        if target is None:
            return
        target_id = str(target.get("id"))
        target_name = str(target.get("name") or "")
        discord_target = discord_user or interaction.user
        try:
            await client.set_user_discord_id(target_id, str(discord_target.id))
        except TodoTodoError as exc:
            logger.error("Failed to link TodoTodo member %s: %s", target_id, exc)
            await interaction.response.send_message(
                embed=error_embed(
                    "Discordユーザーの紐付けに失敗しました。"
                    "しばらくしてからもう一度お試しください。"
                ),
                ephemeral=True,
            )
            return
        embed = success_embed(
            "Discordユーザーを紐付けました",
            f"Todoユーザー「{truncate(target_name, 100)}」に "
            f"<@{discord_target.id}> を紐付けました。",
        )
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @app_commands.command(
        name="unlink",
        description="TodoユーザーとDiscordユーザーの紐付けを解除します。",
    )
    @app_commands.describe(
        todo_user="紐付けを解除するTodoユーザー（名前または候補から選択）",
    )
    @app_commands.autocomplete(todo_user=_link_todo_user_autocomplete)
    async def unlink(
        self,
        interaction: discord.Interaction,
        todo_user: str,
    ) -> None:
        if not await self._ensure_permission(interaction):
            return
        client = await self._ensure_todo_client(interaction)
        if client is None:
            return
        target = await self._resolve_todo_user(interaction, todo_user)
        if target is None:
            return
        target_id = str(target.get("id"))
        target_name = str(target.get("name") or "")
        try:
            await client.set_user_discord_id(target_id, None)
        except TodoTodoError as exc:
            logger.error(
                "Failed to unlink TodoTodo member %s: %s", target_id, exc
            )
            await interaction.response.send_message(
                embed=error_embed(
                    "Discordユーザーの紐付け解除に失敗しました。"
                    "しばらくしてからもう一度お試しください。"
                ),
                ephemeral=True,
            )
            return
        embed = success_embed(
            "Discordユーザーの紐付けを解除しました",
            f"Todoユーザー「{truncate(target_name, 100)}」の紐付けを解除しました。",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


class TodoRegistrationScheduler:
    """Registers TodoTodo items for tickets with a detected application image."""

    def __init__(
        self,
        client: discord.Client,
        config: Config,
        database: TodoDatabase,
        todotodo: TodoTodoClient,
    ) -> None:
        self.client = client
        self.config = config
        self.database = database
        self.todotodo = todotodo

    def start(self) -> None:
        self.registration_loop.start()

    @tasks.loop(seconds=TODO_TICK_SECONDS)
    async def registration_loop(self) -> None:
        try:
            due = await self.database.claim_due_registrations()
        except psycopg.Error:
            logger.exception("Failed to claim due TodoTodo registrations")
            return
        for row in due:
            try:
                await self._register_todo(row)
            except Exception:  # keep the loop alive on unexpected errors
                logger.exception(
                    "Unexpected error while registering TodoTodo item for %s",
                    row.get("channel_id"),
                )

    @registration_loop.before_loop
    async def before_registration_loop(self) -> None:
        await self.client.wait_until_ready()
        try:
            await self.todotodo.ensure_assistant_member()
            logger.info(
                "TodoTodo assistant member is ready (name=%s)", ASSISTANT_NAME
            )
        except TodoTodoError as exc:
            logger.warning(
                "Could not join the TodoTodo list yet; will retry lazily: %s", exc
            )

    async def register_channel(self, channel: discord.TextChannel) -> None:
        """Register the TodoTodo item for one ticket channel immediately."""
        inserted = await self.database.register_todo(channel.id)
        if not inserted:
            return
        row = {
            "channel_id": str(channel.id),
            "channel_name": channel.name,
            "guild_id": str(channel.guild.id),
        }
        await self._register_todo(row)

    async def _register_todo(self, row: dict[str, Any]) -> None:
        channel_id = row["channel_id"]
        description = build_todo_description(row["guild_id"], channel_id)
        try:
            if self.todotodo.assistant_user_id is None:
                await self.todotodo.ensure_assistant_member()
            todo_id = await self.todotodo.create_todo(
                build_todo_title(row["channel_name"]), description
            )
        except TodoTodoError as exc:
            await self._record_failure(row, str(exc))
            return
        try:
            await self.database.mark_todo_registered(channel_id, todo_id)
        except psycopg.Error:
            logger.exception(
                "Failed to mark TodoTodo item as registered for %s", channel_id
            )
            return
        logger.info(
            "Registered TodoTodo item: channel_id=%s todo_id=%s",
            channel_id,
            todo_id,
        )

    async def _record_failure(self, row: dict[str, Any], error: str) -> None:
        channel_id = row["channel_id"]
        try:
            status, attempts = await self.database.fail_todo_registration(
                channel_id, error
            )
        except psycopg.Error:
            logger.exception(
                "Failed to record TodoTodo registration failure for %s",
                channel_id,
            )
            return
        logger.error(
            "TodoTodo registration failed: channel_id=%s attempts=%s "
            "status=%s error=%s",
            channel_id,
            attempts,
            status,
            error,
        )
        if status != "error":
            return
        operations_channel_id = self.config.operations_channel_id
        if operations_channel_id is None:
            return
        try:
            channel = await self.client.fetch_channel(operations_channel_id)
            if not isinstance(channel, discord.TextChannel):
                return
            await channel.send(
                embed=build_todo_registration_failure_embed(
                    channel_id,
                    row["guild_id"],
                    attempts,
                    error,
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.HTTPException, psycopg.Error):
            logger.exception("Failed to notify operations about TodoTodo failure")


class TodoReminderScheduler:
    """TodoTodo watch loop: deadline digest and new-todo detection.

    Every 60 seconds (while ``RGA_TODO_REMIND_CHANNEL_ID`` is set) it runs
    the deadline-digest check and once a day at the configured JST time posts
    a silent embed listing todos due within ``RGA_TODO_REMIND_DAYS`` days.

    New-todo detection prefers webhook delivery at ``/webhook/todotodo``.
    When the webhook is not configured, this scheduler falls back to polling
    the TodoTodo list every ``TODO_NEW_TODO_POLL_SECONDS``.
    """

    def __init__(
        self,
        client: discord.Client,
        todotodo: TodoTodoClient,
        config: Config,
        database: TodoDatabase,
    ) -> None:
        self.client = client
        self.todotodo = todotodo
        self.config = config
        self.database = database
        self._last_sent_date: str | None = None
        self._last_new_todo_poll_at: float = 0.0
        self._new_todo_poll_seeded: bool = False

    def start(self) -> None:
        self.remind_loop.start()

    @tasks.loop(seconds=TODO_REMIND_TICK_SECONDS)
    async def remind_loop(self) -> None:
        if self.config.todo_remind_channel_id is None:
            return
        now = datetime.now(JST)
        await self._maybe_send_deadline_digest(now)
        if self.config.todo_webhook_port is None:
            await self._maybe_poll_new_todos(now)

    async def _maybe_send_deadline_digest(self, now: datetime) -> None:
        """Send the daily deadline digest at most once per day."""
        target = now.replace(
            hour=self.config.todo_remind_time.hour,
            minute=self.config.todo_remind_time.minute,
            second=0,
            microsecond=0,
        )
        today = now.date().isoformat()
        if self._last_sent_date == today or now < target:
            return

        try:
            payload = await self.todotodo.list_todos(remind_as_of=today)
        except TodoTodoError as exc:
            logger.warning(
                "Could not fetch the TodoTodo list for the reminder; "
                "will retry: %s",
                exc,
            )
            return

        items = collect_deadline_reminders(payload, now)
        self._last_sent_date = today
        if not items:
            return
        embed = build_todo_remind_embed(items)
        try:
            await self._send_remind(embed)
            logger.info(
                "Sent TodoTodo deadline reminder with %s items", len(items)
            )
        except discord.HTTPException:
            logger.exception("Failed to send the TodoTodo deadline reminder")

    async def _maybe_poll_new_todos(self, now: datetime) -> None:
        """Fallback: poll for new todos when webhook receiver is not configured."""
        if self.config.todo_webhook_port is not None:
            return
        current = now.timestamp()
        if current - self._last_new_todo_poll_at < TODO_NEW_TODO_POLL_SECONDS:
            return
        self._last_new_todo_poll_at = current

        try:
            payload = await self.todotodo.list_todos()
        except TodoTodoError as exc:
            logger.warning("Could not poll TodoTodo list for new todos: %s", exc)
            return

        if not isinstance(payload, dict):
            return
        todos = payload.get("todos")
        if not isinstance(todos, list):
            return
        users = payload.get("users")
        user_map = users if isinstance(users, dict) else {}

        # First poll after startup: seed seen IDs without announcing.
        seed_only = not getattr(self, "_new_todo_poll_seeded", False)
        self._new_todo_poll_seeded = True

        for todo in todos:
            if not isinstance(todo, dict):
                continue
            todo_id = str(todo.get("id") or "").strip()
            if not todo_id:
                continue
            claimed = await self.database.claim_new_todos([todo_id])
            if not claimed:
                continue
            if seed_only:
                continue
            author_id = str(todo.get("authorId") or "").strip()
            if author_id and author_id == self.todotodo.assistant_user_id:
                logger.info("Skipped self-created TodoTodo %s", todo_id)
                continue
            if author_id and "author" not in todo:
                author = user_map.get(author_id)
                if isinstance(author, dict):
                    todo["author"] = author
            embed = build_new_todo_embed(todo)
            try:
                await self._send_remind(embed)
            except discord.HTTPException:
                logger.exception("Failed to announce new TodoTodo %s", todo_id)


    async def _handle_todo_webhook(self, request: web.Request) -> web.Response:
        """Handle incoming TodoTodo webhook for TODO creation/updates.

        Verifies HMAC-SHA256 signature and processes todo.created and
        todo.updated events.
        """
        secret = self.config.todo_webhook_secret
        body = await request.read()
        if secret:
            sig_header = request.headers.get("X-Todo-Signature-256", "")
            expected = "sha256=" + hmac.new(
                secret.encode(), body, hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(sig_header, expected):
                logger.warning("Invalid TodoTodo webhook signature")
                return web.Response(status=401, text="Invalid signature")
        else:
            logger.warning(
                "TodoTodo webhook signature verification is disabled "
                "(RGA_TODO_WEBHOOK_SECRET is not set)"
            )

        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return web.Response(status=400, text="Invalid JSON")
        if not isinstance(payload, dict):
            return web.Response(status=400, text="Invalid payload")

        events = payload.get("events")
        if not isinstance(events, list):
            events = []
        # Todo (Vercel) sends a flat payload:
        # {"event": "todo.created", "todo": {...}, "actorUserId": "..."} or
        # {"event": "todo.updated", "todo": {...}, "changes": [...], ...}.
        flat_type = payload.get("event")
        if flat_type in ("todo.created", "todo.updated"):
            flat_todo = payload.get("todo")
            if isinstance(flat_todo, dict):
                normalized = dict(flat_todo)
                if "deadline" not in normalized and "due" in normalized:
                    normalized["deadline"] = normalized["due"]
                if flat_type == "todo.created" and not normalized.get("user_id"):
                    actor = normalized.get("createdBy") or payload.get("actorUserId")
                    if actor:
                        normalized["user_id"] = str(actor)
                normalized_event: dict[str, Any] = {
                    "type": flat_type,
                    "todo": normalized,
                }
                if isinstance(payload.get("users"), list):
                    normalized_event["users"] = payload.get("users")
                if flat_type == "todo.updated":
                    changes = payload.get("changes")
                    if isinstance(changes, list):
                        normalized_event["changes"] = changes
                    added = payload.get("addedAssigneeIds")
                    if isinstance(added, list):
                        normalized_event["addedAssigneeIds"] = added
                    actor = payload.get("actorUserId")
                    if actor:
                        normalized_event["actorUserId"] = str(actor)
                events.append(normalized_event)

        new_todos: list[dict[str, Any]] = []
        new_todo_mentions: list[int] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            event_type = event.get("type")
            if event_type not in ("todo.created", "todo.updated"):
                continue
            todo = event.get("todo")
            if not isinstance(todo, dict):
                continue
            todo_id = str(todo.get("id") or "").strip()
            if not todo_id:
                continue

            if event_type == "todo.updated":
                actor_id = str(event.get("actorUserId") or "").strip()
                if self.todotodo.assistant_user_id is None:
                    try:
                        await self.todotodo.ensure_assistant_member()
                    except TodoTodoError as exc:
                        logger.warning(
                            "Could not resolve assistant member for webhook "
                            "update check: %s",
                            exc,
                        )
                if (
                    actor_id
                    and self.todotodo.assistant_user_id is not None
                    and actor_id == self.todotodo.assistant_user_id
                ):
                    continue
                changes = event.get("changes")
                if not isinstance(changes, list):
                    changes = []
                embed = build_todo_update_embed(todo, changes)
                # 担当者の差分のうち新たに追加された人だけをメンションする。
                # 以前から担当している人(既にメンション済み)には飛ばさない。
                mention_user_ids = resolve_assignment_mentions(
                    event.get("users"),
                    event.get("addedAssigneeIds"),
                    actor_id,
                )
                try:
                    await self._send_remind(
                        embed, mention_user_ids=mention_user_ids
                    )
                    logger.info(
                        "Announced TodoTodo update via webhook: %s", todo_id
                    )
                except (discord.HTTPException, TodoTodoError):
                    logger.exception(
                        "Failed to announce webhook TodoTodo update %s",
                        todo_id,
                    )
                continue

            # Idempotent dedup before doing any network work.
            claimed = await self.database.claim_new_todos([todo_id])
            if not claimed:
                continue

            # Best-effort: resolve assistant user so bot-created TODOs are
            # not announced (same as the old polling behavior).
            if self.todotodo.assistant_user_id is None:
                try:
                    await self.todotodo.ensure_assistant_member()
                except TodoTodoError as exc:
                    logger.warning(
                        "Could not resolve assistant member for webhook "
                        "new-todo check: %s",
                        exc,
                    )

            if (
                self.todotodo.assistant_user_id is not None
                and str(todo.get("user_id") or "") == self.todotodo.assistant_user_id
            ):
                continue

            fetched = todo if todo.get("title") else None
            if fetched is None:
                try:
                    fetched = await self.todotodo.fetch_todo(todo_id)
                except TodoTodoError as exc:
                    logger.warning(
                        "Failed to fetch TodoTodo item %s from webhook: %s",
                        todo_id,
                        exc,
                    )
                    continue
            if fetched:
                new_todos.append(fetched)
                # 新規作成時は作成者自身も含め、紐付いた担当者全員をメンションする。
                for discord_id in resolve_assignment_mentions(
                    event.get("users"),
                    fetched.get("assigneeIds"),
                ):
                    if discord_id not in new_todo_mentions:
                        new_todo_mentions.append(discord_id)

        if new_todos:
            try:
                embed = build_new_todo_embed(new_todos)
                await self._send_remind(
                    embed, mention_user_ids=new_todo_mentions
                )
                logger.info(
                    "Announced %s new TodoTodo item(s) via webhook",
                    len(new_todos),
                )
            except (discord.HTTPException, TodoTodoError):
                logger.exception("Failed to announce webhook TodoTodo items")

        return web.Response(status=200)

    async def _send_remind(
        self,
        embed: discord.Embed,
        mention_user_ids: Iterable[int] = (),
    ) -> None:
        """Post a silent (@silent equivalent) reminder to the configured channel.

        ``mention_user_ids`` are Discord user IDs of newly assigned members and
        are always mentioned (when linked). The operations mention is included
        only when enabled via ``/todo mention`` (stored in ``todo_settings``,
        off by default).
        """
        mention = None
        ops_role_id = None
        ops_user_id = None
        try:
            if await self.database.mention_enabled():
                mention = build_ops_mention(self.config)
                if mention is not None:
                    ops_role_id = self.config.operations_mention_role_id
                    ops_user_id = self.config.operations_mention_user_id
        except psycopg.Error:
            logger.exception(
                "Failed to load the mention toggle; sending without mention"
            )
        mention_ids: list[int] = []
        for raw in mention_user_ids:
            if isinstance(raw, bool) or not isinstance(raw, int):
                continue
            if raw <= 0 or raw > _DISCORD_USER_ID_MAX:
                continue
            if raw not in mention_ids:
                mention_ids.append(raw)
        content_parts = [f"<@{discord_id}>" for discord_id in mention_ids]
        if mention is not None:
            content_parts.append(mention)
        content = " ".join(content_parts) or None
        allowed_users = [discord.Object(id=discord_id) for discord_id in mention_ids]
        if (
            mention is not None
            and ops_user_id is not None
            and ops_user_id not in mention_ids
        ):
            allowed_users.append(discord.Object(id=ops_user_id))
        allowed_roles = (
            [discord.Object(id=ops_role_id)]
            if mention is not None and ops_role_id is not None
            else []
        )
        allowed_mentions = discord.AllowedMentions(
            everyone=False,
            users=allowed_users,
            roles=allowed_roles,
            replied_user=False,
        )
        channel = await self.client.fetch_channel(
            self.config.todo_remind_channel_id
        )
        if not isinstance(channel, discord.TextChannel):
            logger.error(
                "TodoTodo reminder channel %s is not a text channel",
                self.config.todo_remind_channel_id,
            )
            return
        await channel.send(
            content=content,
            embed=embed,
            silent=True,
            allowed_mentions=allowed_mentions,
        )

    @remind_loop.before_loop
    async def before_remind_loop(self) -> None:
        await self.client.wait_until_ready()
