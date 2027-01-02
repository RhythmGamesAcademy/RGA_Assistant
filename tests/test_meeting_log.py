import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from embeds import MAX_DESCRIPTION
from unittest.mock import patch

import meeting_log
from cron_schedule import DEFAULT_MEETING_LOG_CRON, CronSchedule
from meeting_log import (
    CHUNK_TARGET_CHARS,
    MERGE_SCHEMA,
    GeminiClient,
    GeminiError,
    MeetingLogScheduler,
    build_chunk_prompt,
    build_meeting_log_embed,
    build_merge_prompt,
    build_single_prompt,
    build_summary_text,
    collectable_entries,
    compute_since,
    format_messages,
    generate_meeting_log,
    has_meeting_log_permission,
    is_empty_extraction,
    parse_gemini_response,
    split_into_chunks,
)


class ComputeSinceTests(unittest.TestCase):
    def test_recent_log_continues_from_covered_until(self) -> None:
        now = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)
        latest = {
            "created_at": datetime(2026, 10, 27, 11, 0, tzinfo=timezone.utc),
            "covered_until": datetime(2026, 10, 27, 10, 30, tzinfo=timezone.utc),
        }
        self.assertEqual(compute_since(latest, now), latest["covered_until"])

    def test_old_log_falls_back_to_24h_window(self) -> None:
        now = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)
        latest = {
            "created_at": datetime(2026, 10, 25, 11, 0, tzinfo=timezone.utc),
            "covered_until": datetime(2026, 10, 25, 10, 30, tzinfo=timezone.utc),
        }
        self.assertEqual(compute_since(latest, now), now - timedelta(hours=24))

    def test_no_log_uses_24h_window(self) -> None:
        now = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(compute_since(None, now), now - timedelta(hours=24))

    def test_no_log_uses_configured_window(self) -> None:
        now = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)
        window = timedelta(hours=48)
        self.assertEqual(compute_since(None, now, window), now - window)


class CollectTests(unittest.TestCase):
    def test_filters_bots_and_empty_and_sorts_oldest_first(self) -> None:
        entries = [
            (datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc), True, "Bot", "自動投稿"),
            (datetime(2026, 10, 27, 11, 0, tzinfo=timezone.utc), False, "太郎", "真面目な話"),
            (datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc), False, "花子", "先の話"),
            (datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc), False, "次郎", "   "),
        ]
        result = collectable_entries(entries)
        self.assertEqual([e[1] for e in result], ["花子", "太郎"])

    def test_format_uses_jst_and_truncates_body(self) -> None:
        entries = [
            (datetime(2026, 10, 27, 1, 0, tzinfo=timezone.utc), "太郎", "x" * 600),
        ]
        lines = format_messages(entries)
        self.assertEqual(lines, ["[2026/10/27 10:00] 太郎: " + "x" * 500])


class SplitTests(unittest.TestCase):
    def test_short_input_is_single_chunk(self) -> None:
        self.assertEqual(split_into_chunks(["a", "b"]), ["a\nb"])

    def test_split_only_at_message_boundaries(self) -> None:
        line = "y" * 600
        lines = [f"{line} #{i}" for i in range(50)]
        chunks = split_into_chunks(lines)
        self.assertTrue(all(len(c) >= CHUNK_TARGET_CHARS for c in chunks[:-1]))
        self.assertTrue(all(len(c) <= CHUNK_TARGET_CHARS + 500 + 100 for c in chunks))
        for chunk in chunks:
            for original in lines:
                if original in chunk:
                    self.assertIn(original, chunk)
        self.assertEqual(chunks[0].split("\n")[0], lines[0])

    def test_one_line_never_split_even_if_longer_than_target(self) -> None:
        lines = ["z" * (CHUNK_TARGET_CHARS + 10)]
        self.assertEqual(split_into_chunks(lines), lines)


class PermissionTests(unittest.TestCase):
    def test_administrator_is_always_allowed(self) -> None:
        self.assertTrue(has_meeting_log_permission(True, set(), ()))

    def test_empty_role_ids_allow_nobody_else(self) -> None:
        self.assertFalse(has_meeting_log_permission(False, {10}, ()))

    def test_role_intersection_is_required(self) -> None:
        self.assertTrue(has_meeting_log_permission(False, {10, 20}, (20,)))


class ParseTests(unittest.TestCase):
    def test_parses_full_merge_payload(self) -> None:
        data = {
            "similar": True,
            "topics": [{"title": "申請フロー", "summary": "…"}],
            "decisions": ["Aを採用"],
            "todos": ["Bさんが確認"],
        }
        result = parse_gemini_response(data, require_similar=True)
        self.assertTrue(result["similar"])
        self.assertEqual(result["topics"][0]["title"], "申請フロー")
        self.assertEqual(result["decisions"], ["Aを採用"])

    def test_missing_similar_is_error_when_required(self) -> None:
        with self.assertRaises(GeminiError):
            parse_gemini_response({"topics": [], "decisions": [], "todos": []}, require_similar=True)

    def test_malformed_types_raise(self) -> None:
        with self.assertRaises(GeminiError):
            parse_gemini_response({"similar": False, "topics": "nope", "decisions": [], "todos": []}, require_similar=False)
        with self.assertRaises(GeminiError):
            parse_gemini_response("not a dict", require_similar=False)

    def test_empty_extraction_detection(self) -> None:
        self.assertTrue(is_empty_extraction({"similar": False, "topics": [], "decisions": [], "todos": []}))
        self.assertFalse(is_empty_extraction({"similar": False, "topics": [{"title": "t", "summary": "s"}], "decisions": [], "todos": []}))


class PromptTests(unittest.TestCase):
    def test_single_prompt_includes_previous_summary_when_given(self) -> None:
        prompt = build_single_prompt("会話本文", "前回の議事録")
        self.assertIn("会話本文", prompt)
        self.assertIn("前回の議事録", prompt)
        self.assertIn("おふざけ", prompt)

    def test_single_prompt_without_previous_mentions_judgement(self) -> None:
        prompt = build_single_prompt("会話本文", None)
        self.assertIn("会話本文", prompt)

    def test_merge_prompt_carries_chunk_results(self) -> None:
        prompt = build_merge_prompt(None, [{"topics": [], "decisions": ["X"], "todos": []}])
        self.assertIn("X", prompt)
        self.assertIn("500", prompt)


class EmbedTests(unittest.TestCase):
    def test_embed_contains_topics_decisions_and_window(self) -> None:
        result = {
            "similar": False,
            "topics": [{"title": "申請フロー", "summary": "見直しの話"}],
            "decisions": ["Aを採用"],
            "todos": ["Bさんが確認"],
        }
        start = datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc)
        end = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        embed = build_meeting_log_embed(result, start, end, None, None, None)
        self.assertIn("2026/10/27 18:00", embed.description or "")
        self.assertIn("申請フロー", embed.description)
        self.assertIn("Aを採用", embed.description)

    def test_similar_result_links_previous_message(self) -> None:
        result = {"similar": True, "topics": [{"title": "t", "summary": "s"}], "decisions": [], "todos": []}
        embed = build_meeting_log_embed(
            result,
            datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc),
            100,
            200,
            previous_message_id=999,
        )
        self.assertIn("https://discord.com/channels/100/200/999", embed.description or "")

    def test_description_never_exceeds_limit(self) -> None:
        result = {
            "similar": False,
            "topics": [{"title": "t" * 50, "summary": "s" * 2000} for _ in range(20)],
            "decisions": ["d" * 500] * 30,
            "todos": ["w" * 500] * 30,
        }
        embed = build_meeting_log_embed(
            result,
            datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc),
            None,
            None,
            None,
        )
        self.assertLessEqual(len(embed.description or ""), MAX_DESCRIPTION)

    def test_embed_footer_contains_ai_disclaimer(self) -> None:
        result = {"similar": False, "topics": [{"title": "t", "summary": "s"}], "decisions": [], "todos": []}
        embed = build_meeting_log_embed(
            result,
            datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc),
            None,
            None,
            None,
        )
        footer_text = embed.footer.text if embed.footer else ""
        self.assertIn("※この議事録はAIによって自動作成されていますので内容に誤りがある可能性があります", footer_text)
        self.assertIn("※2026/10/27時点での情報のため、今後変わる可能性があります", footer_text)

    def test_summary_text_round_trips(self) -> None:
        result = {"similar": True, "topics": [{"title": "t", "summary": "s"}], "decisions": ["d"], "todos": []}
        text = build_summary_text(result)
        self.assertEqual(json.loads(text), result)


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
        outcome = self.outcomes.pop(0) if self.outcomes else asyncio.TimeoutError()
        if isinstance(outcome, Exception):
            raise outcome
        return FakeContext(outcome)


def make_gemini_client(outcomes, api_key="gemini-key"):
    session = FakeSession(outcomes)
    client = GeminiClient(session, api_key)
    return client, session


class GeminiClientTests(unittest.TestCase):
    def setUp(self) -> None:
        for name in ("GEMINI_RETRY_BASE_SECONDS", "GEMINI_RETRY_MAX_SECONDS"):
            p = patch(f"meeting_log.{name}", 0)
            p.start()
            self.addCleanup(p.stop)

    def _payload(self, text: str) -> dict:
        return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

    def test_generate_json_returns_parsed_content(self) -> None:
        client, session = make_gemini_client(
            [FakeResponse(200, self._payload('{"similar": false, "topics": [], "decisions": [], "todos": []}'))]
        )
        result = asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(result["todos"], [])
        self.assertIn("x-goog-api-key", session.requests[0]["headers"])
        self.assertNotIn("key=", session.requests[0]["url"])
        self.assertIn("responseSchema", session.requests[0]["json"]["generationConfig"])

    def test_retries_5xx_then_succeeds(self) -> None:
        client, _ = make_gemini_client(
            [FakeResponse(500), FakeResponse(500), FakeResponse(200, self._payload('{"ok": 1}'))]
        )
        result = asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(result, {"ok": 1})

    def test_retries_503_up_to_five_attempts(self) -> None:
        client, session = make_gemini_client(
            [
                FakeResponse(503),
                FakeResponse(503),
                FakeResponse(503),
                FakeResponse(503),
                FakeResponse(200, self._payload('{"ok": 1}')),
            ]
        )
        result = asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(result, {"ok": 1})
        self.assertEqual(len(session.requests), 5)

    def test_retries_429_then_succeeds(self) -> None:
        client, session = make_gemini_client(
            [FakeResponse(429), FakeResponse(200, self._payload('{"ok": 1}'))]
        )
        result = asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(result, {"ok": 1})
        self.assertEqual(len(session.requests), 2)

    def test_4xx_fails_immediately(self) -> None:
        client, session = make_gemini_client([FakeResponse(403)])
        with self.assertRaises(GeminiError):
            asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(len(session.requests), 1)

    def test_malformed_gemini_body_raises(self) -> None:
        client, _ = make_gemini_client([FakeResponse(200, {"candidates": []})])
        with self.assertRaises(GeminiError):
            asyncio.run(client.generate_json("p", MERGE_SCHEMA))

    def test_update_config_applies_new_key_and_model(self) -> None:
        client, session = make_gemini_client(
            [FakeResponse(200, self._payload('{"ok": 1}'))],
            api_key="old-key",
        )
        client.update_config(api_key="new-key", model="gemini-new")
        result = asyncio.run(client.generate_json("p", MERGE_SCHEMA))
        self.assertEqual(result, {"ok": 1})
        request = session.requests[0]
        self.assertIn("/models/gemini-new:generateContent", request["url"])
        self.assertEqual(request["headers"]["x-goog-api-key"], "new-key")


class GenerateMeetingLogTests(unittest.IsolatedAsyncioTestCase):
    def _fake_client(self, extraction, merge):
        calls = []

        class FakeGemini:
            async def generate_json(self, prompt, schema):
                calls.append(prompt)
                return merge if schema is MERGE_SCHEMA else extraction

        return FakeGemini(), calls

    async def test_short_input_single_call(self) -> None:
        gemini, calls = self._fake_client(
            {"topics": [], "decisions": [], "todos": []},
            {"similar": False, "topics": [{"title": "t", "summary": "s"}], "decisions": [], "todos": []},
        )
        result = await generate_meeting_log(gemini, ["1行目"], None)
        self.assertEqual(len(calls), 1)
        self.assertFalse(result["similar"])

    async def test_long_input_splits_then_merges(self) -> None:
        line = "x" * 600
        lines = [f"{line} #{i}" for i in range(120)]
        extraction = {"topics": [{"title": "t", "summary": "s"}], "decisions": ["d"], "todos": []}
        merge = {"similar": True, "topics": [{"title": "t", "summary": "s"}], "decisions": ["d"], "todos": []}
        gemini, calls = self._fake_client(extraction, merge)
        result = await generate_meeting_log(gemini, lines, "前回")
        self.assertEqual(len(calls), len(split_into_chunks(lines)) + 1)
        self.assertTrue(result["similar"])
        self.assertIn("前回", calls[-1])

    async def test_failure_midway_propagates(self) -> None:
        class FailingGemini:
            async def generate_json(self, prompt, schema):
                raise GeminiError("Gemini API returned HTTP 500.")

        with self.assertRaises(GeminiError):
            await generate_meeting_log(FailingGemini(), ["a" * 600] * 60, None)



class FakeSourceChannel:
    def __init__(self, channel_id, guild_id, messages):
        self.id = channel_id
        self.guild_id = guild_id
        self._messages = messages
        self.history_calls = 0

    def history(self, limit=None, before=None):
        self.history_calls += 1
        messages = list(self._messages)

        async def _generate():
            for message in messages:
                yield message

        return _generate()


class FakePostChannel:
    def __init__(self, channel_id):
        self.id = channel_id
        self.sent = []

    async def send(self, embed=None):
        self.sent.append(embed)
        return SimpleNamespace(id=999)


class FakeMeetingLogDatabase:
    def __init__(self, latest=None):
        self.latest = latest
        self.records = []
        self.latest_calls = []

    async def latest_log(self, guild_id, channel_id):
        self.latest_calls.append((guild_id, channel_id))
        return self.latest

    async def record(self, guild_id, channel_id, message_id, summary, covered_until):
        self.records.append(
            (guild_id, channel_id, message_id, summary, covered_until)
        )


class FakeAutoGemini:
    def __init__(self, result=None):
        self.calls = 0
        self.result = result or {
            "similar": False,
            "topics": [{"title": "申請", "summary": "申請について話した"}],
            "decisions": ["案を採用"],
            "todos": [],
        }

    async def generate_json(self, prompt, schema):
        self.calls += 1
        return self.result


class FakeAutoClient:
    def __init__(self, channels):
        self._channels = channels

    def get_channel(self, channel_id):
        return self._channels.get(channel_id)

    async def fetch_channel(self, channel_id):
        return self._channels[channel_id]

    async def wait_until_ready(self):
        return None


def make_auto_config(**overrides):
    values = dict(
        meeting_log_window=timedelta(hours=72),
        meeting_log_cron=CronSchedule.parse(DEFAULT_MEETING_LOG_CRON),
        meeting_log_auto_source_channels=(111,),
        meeting_log_auto_post_channel_id=222,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class MeetingLogSchedulerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        meeting_log._CHANNEL_LOCKS.clear()
        # 2026-10-28 19:00:05 JST (day 28 matches */3 in the default cron).
        self.now = datetime(
            2026, 10, 28, 10, 0, 5, tzinfo=timezone.utc
        )

    async def _prime(self, scheduler) -> None:
        results = await scheduler.run_due(
            now=self.now - timedelta(minutes=1)
        )
        self.assertEqual(results, {111: "not_due"})

    def _message(self, content="真面目な話です"):
        return SimpleNamespace(
            created_at=self.now - timedelta(hours=1),
            author=SimpleNamespace(bot=False, display_name="太郎"),
            content=content,
        )

    def _scheduler(self, messages=None, latest=None, config=None, gemini=None):
        source = FakeSourceChannel(
            111, 20, messages if messages is not None else [self._message()]
        )
        post = FakePostChannel(222)
        database = FakeMeetingLogDatabase(latest=latest)
        gemini = gemini or FakeAutoGemini()
        scheduler = MeetingLogScheduler(
            FakeAutoClient({111: source, 222: post}),
            config or make_auto_config(),
            database,
            gemini,
        )
        return scheduler, source, post, database, gemini

    async def test_first_tick_sets_baseline_and_waits_for_next_occurrence(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        results = await scheduler.run_due(
            now=self.now - timedelta(hours=1)
        )
        self.assertEqual(results, {111: "not_due"})
        self.assertEqual(gemini.calls, 0)
        self.assertEqual(source.history_calls, 0)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})

    async def test_startup_before_schedule_runs_when_first_tick_crosses_it(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        scheduler._started_at = self.now - timedelta(minutes=1)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})

    async def test_startup_after_schedule_does_not_catch_up_old_occurrence(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        scheduler._started_at = self.now + timedelta(minutes=1)
        results = await scheduler.run_due(now=self.now + timedelta(minutes=2))
        self.assertEqual(results, {111: "not_due"})
        self.assertEqual(gemini.calls, 0)

    async def test_source_added_after_start_waits_for_next_occurrence(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        scheduler._started_at = self.now - timedelta(hours=3)
        scheduler._known_sources = {999}
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "not_due"})
        self.assertEqual(gemini.calls, 0)

    async def test_posts_to_configured_channel_and_records_source(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        await self._prime(scheduler)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})
        self.assertEqual(gemini.calls, 1)
        self.assertEqual(database.latest_calls, [(20, 111)])
        self.assertEqual(len(post.sent), 1)
        self.assertIn("対象期間", post.sent[0].description)
        self.assertEqual(len(database.records), 1)
        guild_id, channel_id, message_id, summary, covered_until = database.records[0]
        self.assertEqual((guild_id, channel_id, message_id), (20, 111, 999))
        self.assertEqual(covered_until, self.now - timedelta(hours=1))
        self.assertEqual(json.loads(summary)["decisions"], ["案を採用"])

    async def test_not_due_again_until_next_cron_occurrence(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler()
        await self._prime(scheduler)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})
        results = await scheduler.run_due(now=self.now + timedelta(hours=1))
        self.assertEqual(results, {111: "not_due"})
        self.assertEqual(gemini.calls, 1)
        self.assertEqual(source.history_calls, 1)

    async def test_runs_at_scheduled_time_even_with_recent_log(self) -> None:
        latest = {
            "created_at": self.now - timedelta(hours=1),
            "covered_until": self.now - timedelta(hours=2),
            "summary": "前回",
            "message_id": 555,
        }
        scheduler, source, post, database, gemini = self._scheduler(latest=latest)
        await self._prime(scheduler)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})
        self.assertEqual(gemini.calls, 1)

    async def test_post_channel_unset_is_error_and_throttled(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler(
            config=make_auto_config(meeting_log_auto_post_channel_id=None)
        )
        await self._prime(scheduler)
        with self.assertLogs("rga_assistant", level="ERROR") as logs:
            results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "post_channel_unset"})
        self.assertTrue(any("AUTO_POST_CHANNEL_ID" in line for line in logs.output))
        self.assertEqual(gemini.calls, 0)
        self.assertEqual(database.latest_calls, [])
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "throttled"})
        results = await scheduler.run_due(now=self.now + timedelta(hours=2))
        self.assertEqual(results, {111: "post_channel_unset"})

    async def test_no_messages_is_throttled_until_retry_delay(self) -> None:
        scheduler, source, post, database, gemini = self._scheduler(messages=[])
        await self._prime(scheduler)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "no_messages"})
        self.assertEqual(post.sent, [])
        self.assertEqual(database.records, [])
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "throttled"})
        self.assertEqual(source.history_calls, 1)
        results = await scheduler.run_due(now=self.now + timedelta(hours=2))
        self.assertEqual(results, {111: "no_messages"})
        self.assertEqual(source.history_calls, 2)

    async def test_no_previous_link_in_auto_post(self) -> None:
        latest = {
            "created_at": self.now - timedelta(hours=73),
            "covered_until": self.now - timedelta(hours=74),
            "summary": "前回",
            "message_id": 555,
        }
        gemini = FakeAutoGemini(
            result={
                "similar": True,
                "topics": [{"title": "申請", "summary": "続き"}],
                "decisions": [],
                "todos": [],
            }
        )
        scheduler, source, post, database, gemini = self._scheduler(
            latest=latest, gemini=gemini
        )
        await self._prime(scheduler)
        results = await scheduler.run_due(now=self.now)
        self.assertEqual(results, {111: "posted"})
        description = post.sent[0].description or ""
        self.assertNotIn("前回の議事録", description)
        self.assertNotIn("https://discord.com/channels/20/222/555", description)


if __name__ == "__main__":
    unittest.main()
