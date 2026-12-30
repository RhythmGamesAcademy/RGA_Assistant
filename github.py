"""GitHub の push 通知 (Webhook 受信)。

GitHub リポジトリの Webhook から ``POST /webhook/github`` を受け取り、
push イベントのコミットを Discord チャンネル
(``RGA_GITHUB_NOTIFY_CHANNEL_ID``) へ通知する。

署名検証は ``X-Hub-Signature-256`` (HMAC-SHA256, ``RGA_GITHUB_WEBHOOK_SECRET``)
で行う。シークレットはログ・チャットへ絶対に出力しない。
"""

import hashlib
import hmac
import json
import logging
from collections import OrderedDict
from typing import Any

import discord
from aiohttp import web

from config import Config
from embeds import COLOR_INFO, MAX_FIELD_VALUE, truncate

logger = logging.getLogger("rga_assistant")

# 1 回の push で埋め込みに列挙するコミットの上限。残りは件数だけ示す。
GITHUB_MAX_LISTED_COMMITS = 8
GITHUB_COMMIT_MESSAGE_LIMIT = 80

# 再配信 (同じ X-GitHub-Delivery) の重複通知を防ぐためのメモリ上の履歴数。
# プロセス再起動で消えるが、GitHub の再配信は短時間で収まる想定。
GITHUB_DELIVERY_CACHE_SIZE = 500


def verify_signature(
    secret: str,
    body: bytes,
    signature_header: str | None,
) -> bool:
    """Verify a GitHub ``X-Hub-Signature-256`` header against ``body``."""
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature_header.strip(), expected)


def is_repo_allowed(
    repo_full_name: str | None,
    allowed_repos: tuple[str, ...],
) -> bool:
    """Return True when pushes from this repository should be announced.

    An empty ``allowed_repos`` accepts every repository that delivers to the
    webhook. Comparison is case-insensitive.
    """
    name = (repo_full_name or "").strip().lower()
    if not name:
        return False
    if not allowed_repos:
        return True
    return name in {repo.strip().lower() for repo in allowed_repos}


def _short_ref(ref: str) -> str:
    if ref.startswith("refs/heads/"):
        return ref[len("refs/heads/") :]
    if ref.startswith("refs/tags/"):
        return "tag: " + ref[len("refs/tags/") :]
    return ref


def _http_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith("https://") or text.startswith("http://"):
        return text
    return None


def _format_commit_line(commit: dict[str, Any]) -> str:
    sha = str(commit.get("id") or "").strip()
    short_sha = sha[:7] if sha else "???????"
    commit_url = _http_url(commit.get("url"))
    if commit_url:
        sha_text = f"[{short_sha}]({commit_url})"
    else:
        sha_text = f"`{short_sha}`"

    message = str(commit.get("message") or "").strip().splitlines()
    subject = truncate(
        message[0] if message else "(メッセージなし)",
        GITHUB_COMMIT_MESSAGE_LIMIT,
    )

    author = commit.get("author")
    author_name = ""
    if isinstance(author, dict):
        author_name = str(author.get("name") or "").strip()
    if author_name:
        return f"{sha_text} {subject} — {author_name}"
    return f"{sha_text} {subject}"


def build_push_embed(payload: dict[str, Any]) -> discord.Embed | None:
    """Build the Discord embed for a GitHub ``push`` payload.

    Returns None when the payload does not look like a push event (missing
    repository name or ref).
    """
    repository = payload.get("repository")
    if not isinstance(repository, dict):
        return None
    repo_name = str(repository.get("full_name") or "").strip()
    ref = str(payload.get("ref") or "").strip()
    if not repo_name or not ref:
        return None

    branch = _short_ref(ref)
    deleted = bool(payload.get("deleted"))
    forced = bool(payload.get("forced"))
    commits = [
        commit
        for commit in (payload.get("commits") or [])
        if isinstance(commit, dict)
    ]

    if deleted:
        title = f"{repo_name} のブランチを削除"
        description = f"ブランチ **{branch}** が削除されました。"
    else:
        title = f"{repo_name} にプッシュ"
        if commits:
            description = (
                f"ブランチ **{branch}** に {len(commits)} 件のコミットが"
                "プッシュされました。"
            )
        else:
            description = f"ブランチ **{branch}** が更新されました。"
        notes: list[str] = []
        if payload.get("created"):
            notes.append("新規ブランチ")
        if forced:
            notes.append("force push")
        if notes:
            description += "（" + "・".join(notes) + "）"

    embed = discord.Embed(
        title=truncate(title, 256),
        description=truncate(description, 4096),
        color=COLOR_INFO,
    )
    compare_url = _http_url(payload.get("compare"))
    if compare_url:
        embed.url = compare_url

    pusher = payload.get("pusher")
    pusher_name = str(pusher.get("name") or "").strip() if isinstance(pusher, dict) else ""
    sender = payload.get("sender")
    sender_login = str(sender.get("login") or "").strip() if isinstance(sender, dict) else ""
    actor = pusher_name or sender_login
    if pusher_name and sender_login and sender_login != pusher_name:
        actor = f"{pusher_name} (@{sender_login})"

    embed.add_field(name="ブランチ", value=truncate(branch, MAX_FIELD_VALUE), inline=False)
    if actor:
        embed.add_field(name="実行者", value=truncate(actor, MAX_FIELD_VALUE), inline=False)

    if commits:
        listed = commits[:GITHUB_MAX_LISTED_COMMITS]
        lines = [_format_commit_line(commit) for commit in listed]
        remaining = len(commits) - len(listed)
        suffix = f"\n…他 {remaining} 件" if remaining > 0 else ""
        value = "\n".join(lines)
        if len(value) + len(suffix) > MAX_FIELD_VALUE:
            value = truncate(value, MAX_FIELD_VALUE - len(suffix))
        embed.add_field(name="コミット", value=value + suffix, inline=False)

    return embed


class GitHubWebhookHandler:
    """aiohttp handler for ``POST /webhook/github``."""

    def __init__(self, client: discord.Client, config: Config) -> None:
        self.client = client
        self.config = config
        self._seen_deliveries: OrderedDict[str, None] = OrderedDict()
        self._warned_unsigned = False

    def _remember_delivery(self, delivery_id: str | None) -> bool:
        """Record a delivery id; return False when it was already processed."""
        if not delivery_id:
            return True
        if delivery_id in self._seen_deliveries:
            return False
        self._seen_deliveries[delivery_id] = None
        while len(self._seen_deliveries) > GITHUB_DELIVERY_CACHE_SIZE:
            self._seen_deliveries.popitem(last=False)
        return True

    def _forget_delivery(self, delivery_id: str | None) -> None:
        if delivery_id:
            self._seen_deliveries.pop(delivery_id, None)

    async def handle_webhook(self, request: web.Request) -> web.Response:
        """Verify and deliver a GitHub webhook event."""
        secret = self.config.github_webhook_secret
        body = await request.read()
        if secret:
            if not verify_signature(
                secret, body, request.headers.get("X-Hub-Signature-256")
            ):
                logger.warning("Invalid GitHub webhook signature")
                return web.Response(status=401, text="Invalid signature")
        elif not self._warned_unsigned:
            self._warned_unsigned = True
            logger.warning(
                "GitHub webhook signature verification is disabled "
                "(RGA_GITHUB_WEBHOOK_SECRET is not set)"
            )

        event = request.headers.get("X-GitHub-Event", "")
        if event == "ping":
            return web.Response(status=200, text="pong")
        if event != "push":
            return web.Response(status=200, text="ignored")

        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return web.Response(status=400, text="Invalid JSON")
        if not isinstance(payload, dict):
            return web.Response(status=400, text="Invalid payload")

        repository = payload.get("repository")
        repo_name = (
            str(repository.get("full_name") or "").strip()
            if isinstance(repository, dict)
            else ""
        )
        if not is_repo_allowed(repo_name, self.config.github_repos):
            logger.info(
                "Ignored GitHub push for unconfigured repository %s",
                repo_name or "(unknown)",
            )
            return web.Response(status=200, text="ignored")

        embed = build_push_embed(payload)
        if embed is None:
            return web.Response(status=400, text="Invalid push payload")

        delivery_id = request.headers.get("X-GitHub-Delivery")
        if not self._remember_delivery(delivery_id):
            logger.info("Ignored duplicate GitHub delivery %s", delivery_id)
            return web.Response(status=200, text="duplicate")

        channel_id = self.config.github_notify_channel_id
        if channel_id is None:
            logger.error("GitHub notify channel is not configured")
            self._forget_delivery(delivery_id)
            return web.Response(status=500, text="Notification channel unavailable")

        try:
            channel = await self.client.fetch_channel(channel_id)
        except discord.HTTPException:
            logger.exception("Failed to fetch GitHub notification channel")
            self._forget_delivery(delivery_id)
            return web.Response(status=500, text="Notification channel unavailable")

        if not isinstance(channel, discord.TextChannel):
            logger.error(
                "GitHub notification channel %s is not a text channel", channel_id
            )
            self._forget_delivery(delivery_id)
            return web.Response(status=500, text="Notification channel unavailable")

        try:
            await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
                silent=True,
            )
        except discord.HTTPException:
            logger.exception("Failed to send GitHub push notification")
            self._forget_delivery(delivery_id)
            return web.Response(status=500, text="Failed to send notification")

        logger.info(
            "Announced GitHub push for %s (%s)",
            repo_name,
            str(payload.get("ref") or ""),
        )
        return web.Response(status=200, text="ok")
