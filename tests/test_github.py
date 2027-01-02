import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from config import load_config, parse_github_repos
from github import (
    GITHUB_MAX_LISTED_COMMITS,
    GitHubWebhookHandler,
    build_push_embed,
    is_repo_allowed,
    verify_signature,
)

MINIMAL_ENV = {
    "DISCORD_TOKEN": "token",
    "RGA_DATABASE_URL": "postgresql://u:p@localhost/db",
    "RGA_TICKET_CATEGORY_IDS": "10",
}

GITHUB_ENV_KEYS = (
    "RGA_WEBHOOK_PORT",
    "RGA_TODO_WEBHOOK_PORT",
    "RGA_TODO_WEBHOOK_SECRET",
    "RGA_GITHUB_NOTIFY_CHANNEL_ID",
    "RGA_GITHUB_WEBHOOK_SECRET",
    "RGA_GITHUB_REPOS",
)


def load_config_with(**values):
    env = dict(MINIMAL_ENV)
    for key in GITHUB_ENV_KEYS:
        env.pop(key, None)
    env.update(values)
    with patch.dict(os.environ, env, clear=True), patch("config.load_env_files"):
        return load_config()


def make_push_payload(**overrides):
    payload = {
        "ref": "refs/heads/main",
        "before": "0" * 40,
        "after": "a" * 40,
        "created": False,
        "deleted": False,
        "forced": False,
        "compare": "https://github.com/acme/repo/compare/0...a",
        "commits": [
            {
                "id": "a" * 40,
                "message": "feat: add thing\n\ndetails",
                "author": {"name": "Alice"},
                "url": "https://github.com/acme/repo/commit/" + "a" * 40,
            }
        ],
        "repository": {"full_name": "acme/repo"},
        "pusher": {"name": "alice"},
        "sender": {"login": "alice"},
    }
    payload.update(overrides)
    return payload


def sign(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class GitHubReposConfigTests(unittest.TestCase):
    def test_parses_multiple_repos_and_normalizes_case(self) -> None:
        self.assertEqual(
            parse_github_repos("Acme/Repo, other/project , acme/repo"),
            ("acme/repo", "other/project"),
        )

    def test_empty_value_allows_all_repos(self) -> None:
        self.assertEqual(parse_github_repos(""), ())

    def test_rejects_invalid_entries(self) -> None:
        for value in ("acme", "acme/", "/repo", "a/b/c"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_github_repos(value)


class GitHubLoadConfigTests(unittest.TestCase):
    def test_defaults_are_disabled(self) -> None:
        config = load_config_with()
        self.assertIsNone(config.github_notify_channel_id)
        self.assertIsNone(config.github_webhook_secret)
        self.assertEqual(config.github_repos, ())

    def test_loads_github_settings(self) -> None:
        config = load_config_with(
            RGA_WEBHOOK_PORT="8080",
            RGA_GITHUB_NOTIFY_CHANNEL_ID="555",
            RGA_GITHUB_WEBHOOK_SECRET=" secret ",
            RGA_GITHUB_REPOS="Acme/Repo, other/project",
        )
        self.assertEqual(config.todo_webhook_port, 8080)
        self.assertEqual(config.github_notify_channel_id, 555)
        self.assertEqual(config.github_webhook_secret, "secret")
        self.assertEqual(config.github_repos, ("acme/repo", "other/project"))

    def test_legacy_webhook_port_is_still_supported(self) -> None:
        config = load_config_with(
            RGA_TODO_WEBHOOK_PORT="9090",
            RGA_GITHUB_NOTIFY_CHANNEL_ID="555",
        )
        self.assertEqual(config.todo_webhook_port, 9090)

    def test_prefers_new_webhook_port_over_legacy(self) -> None:
        config = load_config_with(
            RGA_WEBHOOK_PORT="8081",
            RGA_TODO_WEBHOOK_PORT="9090",
            RGA_GITHUB_NOTIFY_CHANNEL_ID="555",
        )
        self.assertEqual(config.todo_webhook_port, 8081)

    def test_channel_requires_webhook_port(self) -> None:
        with self.assertRaises(ValueError):
            load_config_with(RGA_GITHUB_NOTIFY_CHANNEL_ID="555")

    def test_secret_or_repos_require_channel(self) -> None:
        for values in (
            {"RGA_GITHUB_WEBHOOK_SECRET": "secret"},
            {"RGA_GITHUB_REPOS": "acme/repo"},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                load_config_with(RGA_WEBHOOK_PORT="8080", **values)

    def test_invalid_repo_rejected(self) -> None:
        with self.assertRaises(ValueError):
            load_config_with(
                RGA_WEBHOOK_PORT="8080",
                RGA_GITHUB_NOTIFY_CHANNEL_ID="555",
                RGA_GITHUB_REPOS="not-a-repo",
            )


class GitHubSignatureTests(unittest.TestCase):
    def test_accepts_valid_signature(self) -> None:
        body = b'{"ok":true}'
        self.assertTrue(
            verify_signature("secret", body, sign("secret", body))
        )

    def test_rejects_invalid_or_missing_signature(self) -> None:
        body = b'{"ok":true}'
        self.assertFalse(verify_signature("secret", body, "sha256=bad"))
        self.assertFalse(verify_signature("secret", body, None))
        self.assertFalse(
            verify_signature("secret", body, sign("other", body))
        )


class GitHubRepoAllowlistTests(unittest.TestCase):
    def test_empty_allowlist_accepts_any_repo(self) -> None:
        self.assertTrue(is_repo_allowed("acme/repo", ()))

    def test_matches_case_insensitively(self) -> None:
        self.assertTrue(is_repo_allowed("Acme/Repo", ("acme/repo",)))
        self.assertFalse(is_repo_allowed("acme/other", ("acme/repo",)))

    def test_missing_repo_name_is_rejected(self) -> None:
        self.assertFalse(is_repo_allowed("", ()))
        self.assertFalse(is_repo_allowed(None, ()))


class GitHubPushEmbedTests(unittest.TestCase):
    def test_builds_push_embed(self) -> None:
        embed = build_push_embed(make_push_payload())
        self.assertIsNotNone(embed)
        self.assertEqual(embed.title, "acme/repo にプッシュ")
        self.assertEqual(
            embed.url, "https://github.com/acme/repo/compare/0...a"
        )
        self.assertIn("main", embed.description)
        self.assertIn("1 件", embed.description)
        fields = {field.name: field.value for field in embed.fields}
        self.assertEqual(fields["ブランチ"], "main")
        self.assertIn("alice", fields["実行者"])
        self.assertIn("aaaaaaa", fields["コミット"])
        self.assertIn("feat: add thing", fields["コミット"])
        self.assertNotIn("details", fields["コミット"])
        self.assertIn("Alice", fields["コミット"])

    def test_limits_listed_commits_and_reports_remaining(self) -> None:
        commits = [
            {"id": f"{i:040x}", "message": f"commit {i}", "author": {"name": "A"}}
            for i in range(GITHUB_MAX_LISTED_COMMITS + 3)
        ]
        embed = build_push_embed(make_push_payload(commits=commits))
        fields = {field.name: field.value for field in embed.fields}
        self.assertIn("…他 3 件", fields["コミット"])
        self.assertNotIn(f"commit {GITHUB_MAX_LISTED_COMMITS}", fields["コミット"])
        self.assertLessEqual(len(fields["コミット"]), 1024)

    def test_deleted_branch_embed(self) -> None:
        payload = make_push_payload(
            ref="refs/heads/feature/old",
            deleted=True,
            commits=[],
        )
        embed = build_push_embed(payload)
        self.assertIn("削除", embed.title)
        self.assertIn("feature/old", embed.description)
        self.assertNotIn("コミット", [field.name for field in embed.fields])

    def test_created_and_forced_notes(self) -> None:
        embed = build_push_embed(make_push_payload(created=True, forced=True))
        self.assertIn("新規ブランチ", embed.description)
        self.assertIn("force push", embed.description)

    def test_invalid_payload_returns_none(self) -> None:
        self.assertIsNone(build_push_embed({}))
        self.assertIsNone(
            build_push_embed(make_push_payload(repository={}))
        )
        self.assertIsNone(build_push_embed(make_push_payload(ref="")))


class GitHubWebhookHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = MagicMock()
        self.config.github_webhook_secret = "secret"
        self.config.github_repos = ("acme/repo",)
        self.config.github_notify_channel_id = 123
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.send = AsyncMock()
        self.client = MagicMock()
        self.client.fetch_channel = AsyncMock(return_value=self.channel)
        self.handler = GitHubWebhookHandler(self.client, self.config)

    def _request(
        self,
        payload=None,
        *,
        event="push",
        secret="secret",
        delivery="delivery-1",
        signature=None,
        raw_body=None,
    ):
        body = (
            raw_body
            if raw_body is not None
            else json.dumps(
                make_push_payload() if payload is None else payload
            ).encode()
        )
        headers = {"X-GitHub-Event": event}
        if delivery:
            headers["X-GitHub-Delivery"] = delivery
        if secret is not None:
            headers["X-Hub-Signature-256"] = (
                signature if signature is not None else sign(secret, body)
            )
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = headers
        return request

    async def test_valid_push_sends_embed(self) -> None:
        response = await self.handler.handle_webhook(self._request())
        self.assertEqual(response.status, 200)
        self.client.fetch_channel.assert_awaited_once_with(123)
        self.channel.send.assert_awaited_once()
        sent = self.channel.send.await_args.kwargs
        self.assertEqual(sent["embed"].title, "acme/repo にプッシュ")
        self.assertIsInstance(sent["allowed_mentions"], discord.AllowedMentions)
        self.assertTrue(sent["silent"])

    async def test_rejects_invalid_signature(self) -> None:
        response = await self.handler.handle_webhook(
            self._request(signature="sha256=bad")
        )
        self.assertEqual(response.status, 401)
        self.client.fetch_channel.assert_not_awaited()
        self.channel.send.assert_not_awaited()

    async def test_unsigned_request_allowed_when_secret_unset(self) -> None:
        self.config.github_webhook_secret = None
        response = await self.handler.handle_webhook(self._request(secret=None))
        self.assertEqual(response.status, 200)
        self.channel.send.assert_awaited_once()

    async def test_ping_returns_pong_without_sending(self) -> None:
        response = await self.handler.handle_webhook(
            self._request(
                {"zen": "Keep it logically awesome."},
                event="ping",
                delivery="ping-1",
            )
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(response.text, "pong")
        self.channel.send.assert_not_awaited()

    async def test_non_push_event_is_ignored(self) -> None:
        response = await self.handler.handle_webhook(
            self._request({"zen": "x"}, event="issues", delivery="issues-1")
        )
        self.assertEqual(response.status, 200)
        self.channel.send.assert_not_awaited()

    async def test_disallowed_repo_is_ignored(self) -> None:
        payload = make_push_payload(repository={"full_name": "other/repo"})
        response = await self.handler.handle_webhook(self._request(payload))
        self.assertEqual(response.status, 200)
        self.channel.send.assert_not_awaited()

    async def test_empty_allowlist_accepts_repo(self) -> None:
        self.config.github_repos = ()
        payload = make_push_payload(repository={"full_name": "other/repo"})
        response = await self.handler.handle_webhook(self._request(payload))
        self.assertEqual(response.status, 200)
        self.channel.send.assert_awaited_once()

    async def test_malformed_json_returns_400(self) -> None:
        response = await self.handler.handle_webhook(
            self._request(raw_body=b"not json")
        )
        self.assertEqual(response.status, 400)
        self.channel.send.assert_not_awaited()

    async def test_duplicate_delivery_is_ignored(self) -> None:
        first = await self.handler.handle_webhook(self._request())
        second = await self.handler.handle_webhook(self._request())
        self.assertEqual(first.status, 200)
        self.assertEqual(second.status, 200)
        self.channel.send.assert_awaited_once()

    async def test_failed_send_returns_500_and_allows_retry(self) -> None:
        self.channel.send = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=500), "failed")
        )
        failed = await self.handler.handle_webhook(self._request())
        self.assertEqual(failed.status, 500)

        self.channel.send = AsyncMock()
        retried = await self.handler.handle_webhook(self._request())
        self.assertEqual(retried.status, 200)
        self.channel.send.assert_awaited_once()

    async def test_channel_fetch_failure_returns_500(self) -> None:
        self.client.fetch_channel = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=500), "failed")
        )
        response = await self.handler.handle_webhook(self._request())
        self.assertEqual(response.status, 500)
        self.channel.send.assert_not_awaited()

    async def test_unset_notify_channel_ignores_push(self) -> None:
        self.config.github_notify_channel_id = None
        response = await self.handler.handle_webhook(self._request())
        self.assertEqual(response.status, 200)
        self.assertEqual(response.text, "ignored")
        self.client.fetch_channel.assert_not_awaited()
        self.channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
