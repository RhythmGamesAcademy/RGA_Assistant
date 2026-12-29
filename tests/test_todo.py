import hashlib
import hmac
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import discord

from config import parse_todo_endpoint_settings
from todotodo import (
    ASSISTANT_NAME,
    DECISION_APPROVAL,
    DECISION_REJECT,
    JST,
    TODO_MAX_MEMO_LENGTH,
    TODO_MAX_TITLE_LENGTH,
    TodoCommands,
    TodoReminderScheduler,
    TodoTodoClient,
    TodoTodoError,
    build_decide_memo,
    build_new_todo_embed,
    build_todo_description,
    build_todo_remind_embed,
    build_todo_title,
    build_todo_registration_failure_embed,
    collect_deadline_reminders,
    count_todo_holders,
    decide_threshold,
    find_decide_channel,
    find_todo_user,
    has_todo_permission,
    parse_discord_user_id,
    resolve_assignment_mentions,
)


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status = status
        self._text = json.dumps(payload) if payload is not None else ""

    async def text(self):
        return self._text


class FakeContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *args):
        return False


class FakeSession:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append({"method": method, "url": url, **kwargs})
        outcome = self.outcomes.pop(0) if self.outcomes else aiohttp.ClientError()
        if isinstance(outcome, Exception):
            raise outcome
        return FakeContext(outcome)


def make_client(outcomes, token="list-token"):
    session = FakeSession(outcomes)
    client = TodoTodoClient(session, "https://todo.example", token)
    return client, session


class TodoPermissionTests(unittest.TestCase):
    def test_administrator_always_allowed(self) -> None:
        self.assertTrue(has_todo_permission(True, set(), ()))

    def test_empty_role_ids_allow_nobody_else(self) -> None:
        self.assertFalse(has_todo_permission(False, {10, 20}, ()))

    def test_role_intersection_is_required(self) -> None:
        self.assertTrue(has_todo_permission(False, {10, 20}, (20, 30)))
        self.assertFalse(has_todo_permission(False, {10}, (20,)))


class TodoThresholdTests(unittest.TestCase):
    def test_threshold_is_ceil_of_half(self) -> None:
        self.assertEqual(decide_threshold(0), 1)
        self.assertEqual(decide_threshold(1), 1)
        self.assertEqual(decide_threshold(2), 1)
        self.assertEqual(decide_threshold(3), 2)
        self.assertEqual(decide_threshold(4), 2)
        self.assertEqual(decide_threshold(5), 3)
        self.assertEqual(decide_threshold(6), 3)

    def test_counts_holders_without_excluded_users(self) -> None:
        members = [(1, {10}), (2, {10, 20}), (3, {30}), (4, set())]
        self.assertEqual(count_todo_holders(members, (10,)), 2)

    def test_excluded_users_do_not_count(self) -> None:
        members = [(1, {10}), (2, {10})]
        self.assertEqual(count_todo_holders(members, (10,), (1,)), 1)
        self.assertEqual(count_todo_holders(members, (10,), (1, 2)), 0)

    def test_no_required_roles_counts_nobody(self) -> None:
        self.assertEqual(count_todo_holders([(1, {10})], ()), 0)

    def test_find_decide_channel_maps_by_category(self) -> None:
        self.assertEqual(
            find_decide_channel(10, ((10, 777), (20, 888))), 777
        )
        self.assertIsNone(find_decide_channel(30, ((10, 777),)))
        self.assertIsNone(find_decide_channel(None, ((10, 777),)))
        self.assertIsNone(find_decide_channel(10, ()))


class DeadlineReminderTests(unittest.TestCase):
    # 2026-10-28 19:00 JST (fixed reference point).
    NOW = datetime(2026, 10, 28, 19, 0, tzinfo=JST)

    def _payload(self, **todo_overrides) -> dict:
        todo = {
            "id": "todo-1",
            "title": "ticket-10",
            "description": "チケット: https://discord.com/channels/20/10",
            "deadline": "2026-10-29T09:00:00.000Z",  # 2026-10-29 18:00 JST
            "status": "todo",
        }
        todo.update(todo_overrides)
        return {"todos": [todo]}

    def test_tomorrow_deadline_is_picked_as_reminder(self) -> None:
        items = collect_deadline_reminders(self._payload(), self.NOW)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["reason"], "期限前日")
        self.assertEqual(items[0]["id"], "todo-1")

    def test_overdue_deadline_is_picked_with_days(self) -> None:
        items = collect_deadline_reminders(
            self._payload(deadline="2026-10-27T09:00:00.000Z"), self.NOW
        )
        self.assertEqual(items[0]["reason"], "期限切れ（1日超過）")

    def test_today_and_future_deadlines_are_skipped(self) -> None:
        self.assertEqual(
            collect_deadline_reminders(
                self._payload(deadline="2026-10-28T09:00:00.000Z"), self.NOW
            ),
            [],
        )
        self.assertEqual(
            collect_deadline_reminders(
                self._payload(deadline="2026-11-05T09:00:00.000Z"), self.NOW
            ),
            [],
        )

    def test_done_and_no_deadline_and_malformed_are_skipped(self) -> None:
        self.assertEqual(
            collect_deadline_reminders(
                self._payload(status="done"), self.NOW
            ),
            [],
        )
        self.assertEqual(
            collect_deadline_reminders(self._payload(deadline=None), self.NOW),
            [],
        )
        self.assertEqual(
            collect_deadline_reminders(
                self._payload(deadline="not-a-date"), self.NOW
            ),
            [],
        )

    def test_doing_status_is_still_reminded(self) -> None:
        items = collect_deadline_reminders(
            self._payload(status="doing"), self.NOW
        )
        self.assertEqual(len(items), 1)

    def test_remind_embed_lists_items_with_deadline_and_link(self) -> None:
        items = collect_deadline_reminders(self._payload(), self.NOW)
        embed = build_todo_remind_embed(items)
        text = "\n".join(
            [embed.title or "", embed.description or ""]
            + [f"{f.name} {f.value}" for f in embed.fields]
        )
        self.assertIn("期限前日", text)
        self.assertIn("2026/10/29 18:00", text)
        self.assertIn("https://discord.com/channels/20/10", text)
        self.assertIn("担当者: なし", text)

    def test_remind_embed_shows_assignee_names(self) -> None:
        payload = self._payload(assigneeIds=["u1", "u2"])
        payload["users"] = [
            {"id": "u1", "name": "運営A"},
            {"id": "u2", "name": "運営B"},
        ]
        items = collect_deadline_reminders(payload, self.NOW)
        self.assertEqual(items[0]["assignees"], ["運営A", "運営B"])
        embed = build_todo_remind_embed(items)
        self.assertIn("担当者: 運営A, 運営B", embed.fields[0].value)

    def test_remind_embed_shows_unknown_and_deduplicates_assignees(self) -> None:
        payload = self._payload(assigneeIds=["ghost", "u1", "ghost"])
        payload["users"] = {"u1": {"name": "運営A"}}
        items = collect_deadline_reminders(payload, self.NOW)
        self.assertEqual(items[0]["assignees"], ["不明なメンバー", "運営A"])
        embed = build_todo_remind_embed(items)
        self.assertIn("担当者: 不明なメンバー, 運営A", embed.fields[0].value)

    def test_remind_embed_is_empty_without_items(self) -> None:
        self.assertEqual(len(build_todo_remind_embed([]).fields), 0)


class NewTodoEmbedTests(unittest.TestCase):
    def test_new_todo_embed_lists_titles_and_links(self) -> None:
        embed = build_new_todo_embed(
            [
                {
                    "id": "todo-1",
                    "title": "ticket-10",
                    "description": "チケット: https://discord.com/channels/20/10",
                }
            ]
        )
        self.assertEqual(embed.title, "トドTODO 新規TODO")
        text = "\n".join(
            [f"{f.name} {f.value}" for f in embed.fields]
        )
        self.assertIn("ticket-10", text)
        self.assertIn("https://discord.com/channels/20/10", text)

    def test_new_todo_embed_caps_fields(self) -> None:
        todos = [
            {"id": str(i), "title": f"todo-{i}", "description": ""}
            for i in range(40)
        ]
        embed = build_new_todo_embed(todos)
        self.assertEqual(len(embed.fields), 25)


class TodoTextBuildersTests(unittest.TestCase):
    def test_title_is_truncated_to_the_api_limit(self) -> None:
        title = build_todo_title("ち" * 130)
        self.assertEqual(len(title), TODO_MAX_TITLE_LENGTH)
        self.assertTrue(title.endswith("…"))

    def test_short_title_is_kept_as_is(self) -> None:
        self.assertEqual(build_todo_title("ticket-10"), "ticket-10")

    def test_description_points_back_to_the_ticket(self) -> None:
        self.assertEqual(
            build_todo_description(20, 10),
            "チケット: https://discord.com/channels/20/10",
        )

    def test_memo_contains_decision_count_and_executor(self) -> None:
        self.assertEqual(
            build_decide_memo(DECISION_APPROVAL, 2, "運営A", 123),
            "承認｜判断人数: 2名｜実行者: 運営A (ID: 123)",
        )
        self.assertEqual(
            build_decide_memo(DECISION_REJECT, 1, "運営B", 456),
            "却下｜判断人数: 1名｜実行者: 運営B (ID: 456)",
        )

    def test_memo_records_a_changed_decision(self) -> None:
        self.assertEqual(
            build_decide_memo(
                DECISION_APPROVAL, 1, "運営A", 123,
                previous_decision=DECISION_REJECT,
            ),
            "却下から承認に変更｜判断人数: 1名｜実行者: 運営A (ID: 123)",
        )
        self.assertEqual(
            build_decide_memo(
                DECISION_REJECT, 1, "運営A", 123,
                previous_decision=DECISION_APPROVAL,
            ),
            "承認から却下に変更｜判断人数: 1名｜実行者: 運営A (ID: 123)",
        )

    def test_memo_with_the_same_previous_decision_is_plain(self) -> None:
        self.assertEqual(
            build_decide_memo(
                DECISION_APPROVAL, 1, "運営A", 123,
                previous_decision=DECISION_APPROVAL,
            ),
            "承認｜判断人数: 1名｜実行者: 運営A (ID: 123)",
        )

    def test_memo_is_truncated_to_the_api_limit(self) -> None:
        memo = build_decide_memo(DECISION_APPROVAL, 1, "な" * 2100, 1)
        self.assertLessEqual(len(memo), TODO_MAX_MEMO_LENGTH)

    def test_memo_supports_threshold_style_count(self) -> None:
        self.assertEqual(
            build_decide_memo(DECISION_APPROVAL, "2/3", "運営A", 123),
            "承認｜判断人数: 2/3名｜実行者: 運営A (ID: 123)",
        )

    def test_failure_embed_contains_ticket_link_and_error(self) -> None:
        embed = build_todo_registration_failure_embed("10", "20", 6, "boom")
        text = "\n".join(
            [embed.title or "", embed.description or ""]
            + [f"{f.name} {f.value}" for f in embed.fields]
        )
        self.assertIn("https://discord.com/channels/20/10", text)
        self.assertIn("6", text)
        self.assertIn("boom", text)


class TodoEndpointSettingsTests(unittest.TestCase):
    def test_both_values_enable_the_integration(self) -> None:
        base_url, token = parse_todo_endpoint_settings(
            " https://todo.example ", " token "
        )
        self.assertEqual(base_url, "https://todo.example")
        self.assertEqual(token, "token")

    def test_no_values_disable_the_integration(self) -> None:
        self.assertEqual(parse_todo_endpoint_settings(None, None), (None, None))
        self.assertEqual(parse_todo_endpoint_settings("", "  "), (None, None))

    def test_half_configured_state_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_todo_endpoint_settings("https://todo.example", None)
        with self.assertRaises(ValueError):
            parse_todo_endpoint_settings(None, "token")


class TodoTodoClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_ensure_assistant_member_reuses_existing_member(self) -> None:
        client, session = make_client(
            [FakeResponse(200, {"users": [{"id": "u1", "name": ASSISTANT_NAME}]})]
        )
        self.assertEqual(await client.ensure_assistant_member(), "u1")
        self.assertEqual(len(session.requests), 1)
        self.assertEqual(session.requests[0]["method"], "GET")

    async def test_ensure_assistant_member_joins_when_missing(self) -> None:
        client, session = make_client(
            [
                FakeResponse(200, {"users": [{"id": "u1", "name": "other"}]}),
                FakeResponse(201, {"userId": "u2", "name": ASSISTANT_NAME}),
            ]
        )
        self.assertEqual(await client.ensure_assistant_member(), "u2")
        self.assertEqual(len(session.requests), 2)
        self.assertEqual(session.requests[1]["method"], "POST")
        self.assertEqual(
            session.requests[1]["json"], {"name": ASSISTANT_NAME}
        )

    async def test_create_todo_posts_expected_payload(self) -> None:
        client, session = make_client([FakeResponse(201, {"id": "todo-1"})])
        client.assistant_user_id = "user-9"
        self.assertEqual(
            await client.create_todo("ticket-10", "チケット: url"), "todo-1"
        )
        request = session.requests[0]
        self.assertEqual(request["method"], "POST")
        self.assertTrue(request["url"].endswith("/api/lists/list-token/todos"))
        self.assertEqual(
            request["json"],
            {
                "title": "ticket-10",
                "status": "todo",
                "priority": "medium",
                "description": "チケット: url",
                "assigneeIds": ["user-9"],
                "userId": "user-9",
            },
        )

    async def test_complete_todo_patches_only_the_status(self) -> None:
        client, session = make_client([FakeResponse(200, {"revision": 13})])
        client.assistant_user_id = "user-9"
        await client.complete_todo("todo-1")
        request = session.requests[0]
        self.assertEqual(request["method"], "PATCH")
        self.assertTrue(
            request["url"].endswith("/api/lists/list-token/todos/todo-1")
        )
        self.assertEqual(
            request["json"],
            {"status": "done", "userId": "user-9"},
        )

    async def test_add_memo_posts_the_body(self) -> None:
        client, session = make_client([FakeResponse(201, {"id": "memo-1"})])
        client.assistant_user_id = "user-9"
        await client.add_memo("todo-1", "承認｜判断人数: 1名")
        request = session.requests[0]
        self.assertTrue(
            request["url"].endswith("/api/lists/list-token/todos/todo-1/memos")
        )
        self.assertEqual(
            request["json"],
            {"body": "承認｜判断人数: 1名", "userId": "user-9"},
        )

    async def test_retries_5xx_with_backoff(self) -> None:
        client, session = make_client(
            [
                FakeResponse(503, {"error": "internal server error"}),
                FakeResponse(200, {"revision": 3}),
            ]
        )
        with patch("todotodo.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            self.assertEqual(await client._request("GET", ""), {"revision": 3})
        self.assertEqual(len(session.requests), 2)
        sleep_mock.assert_awaited_once_with(1.0)

    async def test_client_errors_are_retried(self) -> None:
        client, session = make_client(
            [aiohttp.ClientError(), FakeResponse(200, {"revision": 3})]
        )
        with patch("todotodo.asyncio.sleep", new=AsyncMock()):
            self.assertEqual(await client._request("GET", ""), {"revision": 3})
        self.assertEqual(len(session.requests), 2)

    async def test_gives_up_after_all_retries(self) -> None:
        client, session = make_client(
            [FakeResponse(502, {"error": "internal server error"}) for _ in range(3)]
        )
        with patch("todotodo.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            with self.assertRaises(TodoTodoError):
                await client._request("GET", "")
        self.assertEqual(len(session.requests), 3)
        self.assertEqual(
            [call.args[0] for call in sleep_mock.await_args_list], [1.0, 2.0]
        )

    async def test_4xx_errors_are_not_retried(self) -> None:
        client, session = make_client(
            [FakeResponse(404, {"error": "not found"})]
        )
        with patch("todotodo.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            with self.assertRaises(TodoTodoError):
                await client._request("GET", "")
        self.assertEqual(len(session.requests), 1)
        sleep_mock.assert_not_awaited()

    async def test_error_messages_never_leak_the_token(self) -> None:
        client, session = make_client([aiohttp.ClientError()], token="secret-token")
        with self.assertRaises(TodoTodoError) as caught:
            await client._request("GET", "")
        self.assertNotIn("secret-token", str(caught.exception))

        client, session = make_client(
            [FakeResponse(404, {"error": "not found"})], token="secret-token"
        )
        with self.assertRaises(TodoTodoError) as caught:
            await client._request("GET", "")
        self.assertNotIn("secret-token", str(caught.exception))


class TestTodoTodoClientFetchTodo(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_todo_returns_dict(self) -> None:
        client, _ = make_client([FakeResponse(200, {"id": "t1", "title": "hello"})])
        result = await client.fetch_todo("t1")
        self.assertEqual(result["id"], "t1")

    async def test_fetch_todo_unwraps_todo_key(self) -> None:
        client, _ = make_client(
            [FakeResponse(200, {"todo": {"id": "t1", "title": "wrapped"}})]
        )
        result = await client.fetch_todo("t1")
        self.assertEqual(result["title"], "wrapped")

    async def test_fetch_todo_returns_none_on_404(self) -> None:
        client, _ = make_client([FakeResponse(404, {"error": "not found"})])
        result = await client.fetch_todo("missing")
        self.assertIsNone(result)


class TestTodoWebhookHandler(unittest.IsolatedAsyncioTestCase):
    def _make_scheduler(self, secret="secret", assistant_user_id=None):
        from unittest.mock import MagicMock
        from todotodo import TodoReminderScheduler

        config = MagicMock()
        config.todo_webhook_secret = secret
        config.todo_remind_channel_id = 123

        todotodo = MagicMock()
        todotodo.assistant_user_id = assistant_user_id
        todotodo.ensure_assistant_member = AsyncMock()
        todotodo.fetch_todo = AsyncMock(return_value={"id": "t1", "title": "New"})

        database = MagicMock()
        database.claim_new_todos = AsyncMock(return_value=["t1"])

        client = MagicMock()
        client.fetch_channel = AsyncMock()

        scheduler = TodoReminderScheduler(client, todotodo, config, database)
        scheduler._send_remind = AsyncMock()
        return scheduler, todotodo, database

    def _sign(self, secret: str, body: bytes) -> str:
        return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    async def test_rejects_invalid_signature(self) -> None:
        from aiohttp import web
        scheduler, _, _ = self._make_scheduler()
        body = b'{"events":[]}'
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {"X-Todo-Signature-256": "sha256=bad"}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 401)

    async def test_accepts_without_secret(self) -> None:
        scheduler, _, database = self._make_scheduler(secret=None)
        body = json.dumps(
            {"events": [{"type": "todo.created", "todo": {"id": "t1", "title": "New"}}]}
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_awaited_once_with(["t1"])

    async def test_processes_created_event(self) -> None:
        scheduler, todotodo, database = self._make_scheduler()
        body = json.dumps(
            {"events": [{"type": "todo.created", "todo": {"id": "t1", "title": "New"}}]}
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {"X-Todo-Signature-256": self._sign("secret", body)}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_awaited_once_with(["t1"])
        scheduler._send_remind.assert_awaited_once()

    async def test_dedup_skips_already_seen(self) -> None:
        scheduler, _, database = self._make_scheduler()
        database.claim_new_todos = AsyncMock(return_value=[])
        body = json.dumps(
            {"events": [{"type": "todo.created", "todo": {"id": "t1", "title": "New"}}]}
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {"X-Todo-Signature-256": self._sign("secret", body)}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_not_awaited()

    async def test_skips_bot_created_todo(self) -> None:
        scheduler, _, database = self._make_scheduler(assistant_user_id="bot-1")
        body = json.dumps(
            {
                "events": [
                    {
                        "type": "todo.created",
                        "todo": {"id": "t1", "title": "New", "user_id": "bot-1"},
                    }
                ]
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {"X-Todo-Signature-256": self._sign("secret", body)}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_not_awaited()

    async def test_processes_flat_todo_created_payload(self) -> None:
        scheduler, _, database = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.created",
                "occurredAt": "2026-12-20T00:00:00.000Z",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {
                    "id": "t1",
                    "title": "New flat todo",
                    "description": "from Todo webhook",
                    "status": "todo",
                    "priority": "medium",
                    "due": None,
                    "tags": [],
                    "assigneeIds": [],
                    "approvalStatus": None,
                    "createdBy": "user-1",
                },
                "actorUserId": "user-1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_awaited_once_with(["t1"])
        scheduler._send_remind.assert_awaited_once()
        embed = scheduler._send_remind.await_args.args[0]
        self.assertEqual(embed.fields[0].name, "New flat todo")
        self.assertEqual(embed.fields[0].value, "from Todo webhook")

    async def test_skips_flat_bot_created_todo(self) -> None:
        scheduler, _, database = self._make_scheduler(
            secret=None, assistant_user_id="bot-1"
        )
        body = json.dumps(
            {
                "event": "todo.created",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {"id": "t1", "title": "New", "createdBy": "bot-1"},
                "actorUserId": "bot-1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_awaited_once_with(["t1"])
        scheduler._send_remind.assert_not_awaited()

    async def test_processes_flat_todo_updated_payload(self) -> None:
        scheduler, _, database = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.updated",
                "occurredAt": "2026-12-21T00:00:00.000Z",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {
                    "id": "t1",
                    "title": "After title",
                    "description": "updated",
                    "status": "doing",
                    "priority": "high",
                    "deadline": "2026-12-22T14:59:59.000Z",
                },
                "changes": [
                    {"field": "title", "before": "Before", "after": "After title"},
                    {"field": "status", "before": "todo", "after": "doing"},
                    {"field": "priority", "before": "low", "after": "high"},
                    {
                        "field": "deadline",
                        "before": None,
                        "after": "2026-12-22T14:59:59.000Z",
                    },
                ],
                "actorUserId": "user-1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_not_awaited()
        scheduler._send_remind.assert_awaited_once()
        embed = scheduler._send_remind.await_args.args[0]
        self.assertEqual(embed.title, "トドTODO 更新")
        self.assertEqual(embed.fields[0].name, "After title")
        value = embed.fields[0].value
        self.assertIn("タイトル: Before → After title", value)
        self.assertIn("状態: 未着手 → 進行中", value)
        self.assertIn("優先度: 低 → 高", value)
        self.assertIn("期限: なし → 2026/12/22 23:59", value)

    async def test_skips_bot_updated_todo(self) -> None:
        scheduler, _, database = self._make_scheduler(
            secret=None, assistant_user_id="bot-1"
        )
        body = json.dumps(
            {
                "event": "todo.updated",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {"id": "t1", "title": "After"},
                "changes": [
                    {"field": "title", "before": "Before", "after": "After"}
                ],
                "actorUserId": "bot-1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        database.claim_new_todos.assert_not_awaited()
        scheduler._send_remind.assert_not_awaited()

    async def test_updated_mentions_only_newly_added_assignees(self) -> None:
        scheduler, _, _ = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.updated",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {"id": "t1", "title": "After"},
                "changes": [
                    {"field": "assignee", "before": "あき", "after": "あき、はる"}
                ],
                "addedAssigneeIds": ["u2"],
                "users": [
                    {
                        "id": "u1",
                        "name": "あき",
                        "discordUserId": "111111111111111111",
                    },
                    {
                        "id": "u2",
                        "name": "はる",
                        "discordUserId": "222222222222222222",
                    },
                ],
                "actorUserId": "u1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_awaited_once()
        self.assertEqual(
            scheduler._send_remind.await_args.kwargs["mention_user_ids"],
            [222222222222222222],
        )
        self.assertEqual(
            scheduler._send_remind.await_args.args[0].title, "トドTODO 更新"
        )

    async def test_updated_without_added_assignees_mentions_nobody(self) -> None:
        scheduler, _, _ = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.updated",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {"id": "t1", "title": "After"},
                "changes": [
                    {"field": "title", "before": "Before", "after": "After"}
                ],
                "addedAssigneeIds": [],
                "users": [
                    {
                        "id": "u1",
                        "name": "あき",
                        "discordUserId": "111111111111111111",
                    }
                ],
                "actorUserId": "u2",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_awaited_once()
        self.assertEqual(
            scheduler._send_remind.await_args.kwargs["mention_user_ids"], []
        )

    async def test_created_mentions_all_linked_assignees_including_actor(
        self,
    ) -> None:
        scheduler, _, _ = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.created",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {
                    "id": "t1",
                    "title": "New",
                    "createdBy": "u1",
                    "assigneeIds": ["u1", "u2", "u3"],
                },
                "users": [
                    {
                        "id": "u1",
                        "name": "あき",
                        "discordUserId": "111111111111111111",
                    },
                    {
                        "id": "u2",
                        "name": "はる",
                        "discordUserId": "222222222222222222",
                    },
                    {"id": "u3", "name": "未紐付け", "discordUserId": None},
                ],
                "actorUserId": "u1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_awaited_once()
        self.assertEqual(
            scheduler._send_remind.await_args.kwargs["mention_user_ids"],
            [111111111111111111, 222222222222222222],
        )

    async def test_created_mentions_creator_assigned_to_self(self) -> None:
        scheduler, _, _ = self._make_scheduler(secret=None)
        body = json.dumps(
            {
                "event": "todo.created",
                "list": {"id": "list-1", "title": "Test"},
                "todo": {
                    "id": "t1",
                    "title": "自分担当",
                    "createdBy": "u1",
                    "assigneeIds": ["u1"],
                },
                "users": [
                    {
                        "id": "u1",
                        "name": "あき",
                        "discordUserId": "111111111111111111",
                    }
                ],
                "actorUserId": "u1",
            }
        ).encode()
        request = MagicMock()
        request.read = AsyncMock(return_value=body)
        request.headers = {}
        resp = await scheduler._handle_todo_webhook(request)
        self.assertEqual(resp.status, 200)
        scheduler._send_remind.assert_awaited_once()
        self.assertEqual(
            scheduler._send_remind.await_args.kwargs["mention_user_ids"],
            [111111111111111111],
        )


class TodoAssignmentMentionTests(unittest.TestCase):
    USERS = [
        {"id": "u1", "name": "あき", "discordUserId": "111111111111111111"},
        {"id": "u2", "name": "はる", "discordUserId": "222222222222222222"},
        {"id": "u3", "name": "未設定", "discordUserId": None},
        {"id": "u4", "name": "不正", "discordUserId": "abc"},
    ]

    def test_parse_discord_user_id_accepts_snowflakes(self) -> None:
        self.assertEqual(
            parse_discord_user_id(" 123456789012345678 "),
            123456789012345678,
        )
        self.assertEqual(
            parse_discord_user_id("9223372036854775807"),
            9223372036854775807,
        )

    def test_parse_discord_user_id_rejects_invalid_values(self) -> None:
        for value in (
            None,
            "",
            True,
            123,
            "1234567890123456",
            "12345678901234567890",
            "9223372036854775808",
            "12345678901234567x",
        ):
            with self.subTest(value=value):
                self.assertIsNone(parse_discord_user_id(value))

    def test_resolves_linked_assignees_and_skips_unlinked(self) -> None:
        self.assertEqual(
            resolve_assignment_mentions(self.USERS, ["u1", "u2", "u3", "u4"]),
            [111111111111111111, 222222222222222222],
        )

    def test_skips_actor_and_duplicates(self) -> None:
        self.assertEqual(
            resolve_assignment_mentions(
                self.USERS, ["u1", "u2", "u2"], actor_user_id="u1"
            ),
            [222222222222222222],
        )
        self.assertEqual(
            resolve_assignment_mentions(
                self.USERS, ["u1"], actor_user_id="u2"
            ),
            [111111111111111111],
        )

    def test_accepts_assigned_members_only_when_explicit(self) -> None:
        self.assertEqual(resolve_assignment_mentions(self.USERS, None), [])
        self.assertEqual(resolve_assignment_mentions(None, ["u1"]), [])

    def test_find_todo_user_prefers_id_then_exact_name(self) -> None:
        users = [
            {"id": "u1", "name": "あき"},
            {"id": "u2", "name": "u1"},
        ]
        self.assertEqual(find_todo_user(users, "u1")["name"], "あき")
        self.assertEqual(find_todo_user(users, "u2")["id"], "u2")
        self.assertIsNone(find_todo_user(users, "あ"))
        self.assertIsNone(find_todo_user(users, " "))


class TodoTodoClientMemberTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_users_returns_members_and_caches_for_autocomplete(self) -> None:
        client, session = make_client(
            [
                FakeResponse(
                    200,
                    {
                        "users": [
                            {"id": "u1", "name": "あき", "discordUserId": None},
                            {"id": "u2", "name": "はる"},
                        ]
                    },
                )
            ]
        )
        users = await client.list_users(use_cache=True)
        self.assertEqual([user["id"] for user in users], ["u1", "u2"])
        self.assertEqual(await client.list_users(use_cache=True), users)
        self.assertEqual(len(session.requests), 1)
        self.assertTrue(
            session.requests[0]["url"].endswith("/api/lists/list-token")
        )

    async def test_list_users_without_cache_refetches(self) -> None:
        client, session = make_client(
            [
                FakeResponse(200, {"users": [{"id": "u1", "name": "あき"}]}),
                FakeResponse(
                    200, {"users": [{"id": "u1", "name": "あき", "x": 1}]}
                ),
            ]
        )
        await client.list_users(use_cache=True)
        await client.list_users()
        self.assertEqual(len(session.requests), 2)

    async def test_set_user_discord_id_patches_member(self) -> None:
        client, session = make_client(
            [FakeResponse(200, {"userId": "u1", "name": "あき"})]
        )
        client.assistant_user_id = "bot-1"
        await client.set_user_discord_id("u1", "123456789012345678")
        request = session.requests[0]
        self.assertEqual(request["method"], "PATCH")
        self.assertTrue(
            request["url"].endswith("/api/lists/list-token/users/u1")
        )
        self.assertEqual(
            request["json"],
            {
                "discordUserId": "123456789012345678",
                "userId": "bot-1",
            },
        )

    async def test_set_user_discord_id_can_clear_and_escapes_id(self) -> None:
        client, session = make_client(
            [FakeResponse(200, {"userId": "a/b", "name": "あき"})]
        )
        await client.set_user_discord_id("a/b", None)
        request = session.requests[0]
        self.assertTrue(
            request["url"].endswith("/api/lists/list-token/users/a%2Fb")
        )
        self.assertEqual(request["json"], {"discordUserId": None})

    async def test_set_user_discord_id_invalidates_user_cache(self) -> None:
        client, session = make_client(
            [
                FakeResponse(200, {"users": [{"id": "u1", "name": "あき"}]}),
                FakeResponse(
                    200,
                    {"userId": "u1", "name": "あき", "discordUserId": "1" * 18},
                ),
                FakeResponse(
                    200,
                    {
                        "users": [
                            {
                                "id": "u1",
                                "name": "あき",
                                "discordUserId": "1" * 18,
                            }
                        ]
                    },
                ),
            ]
        )
        await client.list_users(use_cache=True)
        await client.set_user_discord_id("u1", "1" * 18)
        users = await client.list_users(use_cache=True)
        self.assertEqual(users[0]["discordUserId"], "1" * 18)
        self.assertEqual(len(session.requests), 3)


class TodoCommandsLinkTests(unittest.IsolatedAsyncioTestCase):
    def _make_commands(self, users=None, permission=True):
        config = MagicMock()
        client = MagicMock()
        client.list_users = AsyncMock(
            return_value=users
            if users is not None
            else [
                {"id": "u1", "name": "あき", "discordUserId": None},
                {"id": "u2", "name": "はる", "discordUserId": None},
            ]
        )
        client.set_user_discord_id = AsyncMock(
            return_value={"userId": "u1", "name": "あき"}
        )
        commands = TodoCommands(config, MagicMock(), client)
        commands._ensure_permission = AsyncMock(return_value=permission)
        interaction = MagicMock()
        interaction.user = MagicMock()
        interaction.user.id = 55555
        interaction.response.send_message = AsyncMock()
        return commands, client, interaction

    async def test_link_defaults_to_invoking_user(self) -> None:
        commands, client, interaction = self._make_commands()
        await TodoCommands.link.callback(commands, interaction, "あき")
        client.list_users.assert_awaited_once_with()
        client.set_user_discord_id.assert_awaited_once_with("u1", "55555")
        send_kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(send_kwargs["ephemeral"])
        embed = send_kwargs["embed"]
        self.assertIn("紐付けました", embed.title or "")
        self.assertIn("<@55555>", embed.description or "")
        self.assertIsInstance(
            send_kwargs["allowed_mentions"], discord.AllowedMentions
        )
        self.assertFalse(send_kwargs["allowed_mentions"].users)

    async def test_link_accepts_explicit_discord_user_by_id(self) -> None:
        commands, client, interaction = self._make_commands()
        target = MagicMock()
        target.id = 987654321098765432
        await TodoCommands.link.callback(commands, interaction, "u2", target)
        client.set_user_discord_id.assert_awaited_once_with(
            "u2", "987654321098765432"
        )
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertIn("はる", embed.description or "")

    async def test_link_rejects_unknown_todo_user(self) -> None:
        commands, client, interaction = self._make_commands()
        await TodoCommands.link.callback(commands, interaction, "存在しない")
        client.set_user_discord_id.assert_not_awaited()
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertIn("見つかりません", embed.description or "")

    async def test_link_reports_api_failure(self) -> None:
        commands, client, interaction = self._make_commands()
        client.set_user_discord_id = AsyncMock(
            side_effect=TodoTodoError("boom")
        )
        await TodoCommands.link.callback(commands, interaction, "あき")
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertIn("失敗しました", embed.description or "")

    async def test_link_requires_permission_before_calling_api(self) -> None:
        commands, client, interaction = self._make_commands(permission=False)
        await TodoCommands.link.callback(commands, interaction, "あき")
        client.list_users.assert_not_awaited()
        client.set_user_discord_id.assert_not_awaited()

    async def test_link_reports_disabled_integration(self) -> None:
        commands, _, interaction = self._make_commands()
        commands.client = None
        await TodoCommands.link.callback(commands, interaction, "あき")
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertIn("有効になっていません", embed.description or "")

    async def test_unlink_clears_discord_link(self) -> None:
        commands, client, interaction = self._make_commands()
        await TodoCommands.unlink.callback(commands, interaction, "はる")
        client.set_user_discord_id.assert_awaited_once_with("u2", None)
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertIn("解除しました", embed.title or "")
        self.assertIn("はる", embed.description or "")

    async def test_autocomplete_filters_users_by_name(self) -> None:
        commands, client, interaction = self._make_commands()
        choices = await commands._link_todo_user_autocomplete(interaction, "は")
        self.assertEqual(
            [(choice.name, choice.value) for choice in choices],
            [("はる", "u2")],
        )
        client.list_users.assert_awaited_once_with(use_cache=True)

    async def test_autocomplete_returns_empty_on_api_failure(self) -> None:
        commands, client, interaction = self._make_commands()
        client.list_users = AsyncMock(side_effect=TodoTodoError("boom"))
        self.assertEqual(
            await commands._link_todo_user_autocomplete(interaction, ""), []
        )


class TodoSendRemindMentionTests(unittest.IsolatedAsyncioTestCase):
    def _make_scheduler(self, mention_enabled=False, ops_role_id=None):
        config = MagicMock()
        config.todo_remind_channel_id = 123
        config.operations_mention_role_id = ops_role_id
        config.operations_mention_user_id = None
        todotodo = MagicMock()
        database = MagicMock()
        database.mention_enabled = AsyncMock(return_value=mention_enabled)
        client = MagicMock()
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock()
        client.fetch_channel = AsyncMock(return_value=channel)
        scheduler = TodoReminderScheduler(client, todotodo, config, database)
        return scheduler, channel

    async def test_sends_new_assignee_mentions_without_ops_toggle(self) -> None:
        scheduler, channel = self._make_scheduler()
        embed = discord.Embed(title="テスト")
        await scheduler._send_remind(
            embed, mention_user_ids=[222222222222222222]
        )
        kwargs = channel.send.await_args.kwargs
        self.assertEqual(kwargs["content"], "<@222222222222222222>")
        self.assertIs(kwargs["embed"], embed)
        self.assertTrue(kwargs["silent"])
        allowed = kwargs["allowed_mentions"]
        self.assertEqual([obj.id for obj in allowed.users], [222222222222222222])
        self.assertEqual(allowed.roles, [])
        self.assertFalse(allowed.everyone)

    async def test_combines_assignee_mention_with_ops_role(self) -> None:
        scheduler, channel = self._make_scheduler(
            mention_enabled=True, ops_role_id=777
        )
        await scheduler._send_remind(
            discord.Embed(title="テスト"),
            mention_user_ids=[222222222222222222, 222222222222222222],
        )
        kwargs = channel.send.await_args.kwargs
        self.assertEqual(
            kwargs["content"], "<@222222222222222222> <@&777>"
        )
        allowed = kwargs["allowed_mentions"]
        self.assertEqual([obj.id for obj in allowed.users], [222222222222222222])
        self.assertEqual([obj.id for obj in allowed.roles], [777])
        self.assertFalse(allowed.everyone)

    async def test_without_mentions_sends_only_embed(self) -> None:
        scheduler, channel = self._make_scheduler()
        await scheduler._send_remind(discord.Embed(title="テスト"))
        kwargs = channel.send.await_args.kwargs
        self.assertIsNone(kwargs["content"])
        allowed = kwargs["allowed_mentions"]
        self.assertEqual(allowed.users, [])
        self.assertEqual(allowed.roles, [])
        self.assertFalse(allowed.everyone)


if __name__ == "__main__":
    unittest.main()
