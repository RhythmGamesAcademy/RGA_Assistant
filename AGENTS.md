# AGENTS.md

Discord bot (`discord.py`) that watches configured Discord categories for ticket
channels (managed by Ticket Tool) and posts one reminder N time after a channel
was created. Reminder state persists in PostgreSQL. Also schedules lecture
announcements/reminders via slash commands, integrates the shared TodoTodo
app (Phase 5), records activity analytics / announcement reactions into a
separate analytics PostgreSQL DB with `/activity` commands (Phase 7), and
ships a Vercel web dashboard under `web/`. Flat module project — no packages,
cogs, or service layers.

- `main.py` — `RGAAssistant(discord.Client)`: event handlers, ticket reminder
  loop, embed builders, `/rga help` group, `CommandTree` sync, and pure helpers
  `is_monitored_channel` / `is_reminder_cancel_message` / `build_help_embed`.
- `lecture.py` — Phase 3 lecture schedule: pure helpers
  (`parse_start_time`, `has_lecture_permission`, embed builders), the
  `/lecture` `app_commands.Group`, and `LectureScheduler` (30s `tasks.loop`).
- `todotodo.py` — Phase 5 TodoTodo integration: `TodoTodoClient` (REST API
  wrapper with exponential-backoff retries on 5xx; never logs the token or
  URL), `TodoCommands` (`/todo decide`), `TodoRegistrationScheduler`
  (60s `tasks.loop` for TODO auto-registration), and `TodoReminderScheduler`
  (daily deadline digest poll + webhook receiver at `/webhook/todotodo` for
  `todo.created` new-item announcements).
- `meeting_log.py` — Phase 6 meeting log: pure helpers (window computation,
  collection filtering, message formatting, chunk splitting, Gemini prompt
  building, response parsing), `GeminiClient` (aiohttp wrapper for
  `generateContent`; API key travels in the `x-goog-api-key` header and is
  never logged), `build_meeting_log_command` (`/meeting-log`), and
  `MeetingLogScheduler` (60s `tasks.loop` periodic runs for the configured
  auto source channels, posting to the configured auto post channel).
- `github.py` — GitHub push notifications: `GitHubWebhookHandler`
  (`POST /webhook/github`), HMAC-SHA256 `X-Hub-Signature-256` verification,
  repo allowlist (`RGA_GITHUB_REPOS`), and push embed builder. Optional
  `RGA_GITHUB_WEBHOOK_SECRET`; enabled when `RGA_GITHUB_NOTIFY_CHANNEL_ID`
  and the shared webhook port are set. Only `push` is announced (`ping` → 200).
- `embeds.py` — shared embed colors (`COLOR_*`), `truncate`, `error_embed`,
  `success_embed`. Every bot message/response is an embed; only the operations
  mention is plain `content`.
- `analytics.py` — Phase 7 activity analytics: pure helpers (JST date
  conversion, `make_excerpt`, `average_interval_days` half-up via
  `Decimal(ROUND_HALF_UP)`, emoji keys, `has_activity_permission`,
  activity-only channel/thread exclusion, embed builders), `ActivityCommands`
  (`/activity` group), and `AnalyticsTracker` (writes
  messages/users/announcements/reactions to the analytics DB; all public
  methods catch and log exceptions so analytics failures never break existing
  features — backfill opts into strict re-raise via `raise_on_error=True`).
- `analytics_database.py` — `AnalyticsDatabase`: separate-database PostgreSQL
  access layer for activity analytics (`initialize()` creates `messages`,
  `users`, `announcements`, `announcement_reactions` and indexes; all reads
  aggregate in JST). Separate connection pool from `database.py`.
- `web/` — Node.js web dashboard (Hono + Vercel Functions + Neon serverless):
  `web/src/app.ts` routes, `auth.ts` OAuth2 state/session HMAC + role check,
  `discord.ts` Discord OAuth2/API calls, `config.ts` env validation,
  `db.ts`/`analytics.ts` SELECT aggregation + JST heatmap, `views/*.ts`
  pages, `api/index.ts` Vercel entry, `api/dev.ts` local dev server
  (`PORT` default 3000). Env vars in `web/.env.example` (do not read
  `web/.env.local`).
- `config.py` — env parsing into a frozen `Config`.
- `database.py` — `ReminderDatabase` (tickets), `LectureDatabase` (lectures),
  and `TodoDatabase` (TodoTodo mapping/decisions), the only PostgreSQL access
  layer. All share one async `AsyncConnectionPool` (`open_pool`).
- `tools/retry.py` — async CLI (`asyncio.run`) to reset failed ticket deliveries
  (`error` → `pending`).
- `tools/purge.py` — async CLI that deletes finished rows older than
  `RGA_RETENTION_DAYS` (90 by default); `--days` / `--dry-run` override it.
- `tools/migrate_sqlite.py` — idempotent async CLI that copies the legacy SQLite
  state into PostgreSQL (`ON CONFLICT DO NOTHING`).
- `tools/backfill_activity.py` — async CLI (`python -m tools.backfill_activity`)
  that backfills past Discord history of `RGA_ACTIVITY_GUILD_ID` into the
  analytics DB: accessible text channels and forum active/archived threads,
  excluded channels/threads skipped for activity only (an excluded
  announcement-channel body still imports announcements/reactions),
  `Forbidden`/`HTTPException` channels logged and skipped; idempotent
  (`ON CONFLICT DO NOTHING` for messages/announcements, reactions replaced per
  announcement-channel body message). Uses strict tracker calls; any DB
  write failure is counted, logged by exception class + message ID only, shown
  in a failure summary, and exits 1 (as do disabled config, missing guild,
  connection/init failure; open_pool/initialize failures log only exception
  class name). Never logs message bodies/user names.
- `deploy/rga-assistant.service` — systemd unit template.
- `specification.md` — aspirational multi-phase spec. **Phases 2 (ticket
  reminder), 3 (lecture schedule), 4 (application image notification /
  application status), 5 (TodoTodo integration), 6 (meeting log,
  `/meeting-log`), and 7 (activity analytics + web dashboard, `/activity`) are
  implemented.** Inquiry classification (the remaining Phase 4 item) does NOT
  exist. Don't scaffold it unless asked.

## Environment and commands

Run everything from the repo root. Modules are imported top-level
(`from config import ...`, `from main import ...`), not as a package, so tests
fail if run from another directory.

- The `.venv/` here is a **Windows** venv (`Scripts/`, `pyvenv.cfg`), and the
  system `python` in WSL has none of the deps installed. Use the venv
  interpreter directly:
  - `.venv/Scripts/python.exe main.py`
  - `.venv/Scripts/python.exe -m unittest discover -s tests`
- Recreate elsewhere with `python -m venv .venv` + `pip install -r requirements.txt`.
- Single test: `.venv/Scripts/python.exe -m unittest tests.test_database.ReminderDatabaseTests.test_registers_once_and_claims_when_due`
- Backfill CLI: `.venv/Scripts/python.exe -m tools.backfill_activity`
- DB-backed tests connect to `RGA_TEST_DATABASE_URL` and are **skipped** when it is
  unset. They truncate tables in each test, so point it at a disposable database.
  Analytics DB tests (`tests/test_analytics_database.py`) use a separate
  `RGA_TEST_ANALYTICS_DATABASE_URL` (also skipped when unset; listed in
  `.env.example`).
- Web dashboard lives in `web/` with its own `package.json`:
  - `cd web && npm install`
  - `cd web && npm run dev` (`tsx api/dev.ts`; reads env from `process.env`, does
    **not** auto-load `.env.local`; `PORT` default 3000)
  - `cd web && npm test` (`vitest run`) and `cd web && npm run typecheck`
    (`tsc --noEmit`)
- Python side has no linter, formatter, typecheck, or CI configured; `discord.py`,
  `python-dotenv`, and `psycopg[binary,pool]` are the only Python deps. Requires
  Python 3.10+ (`int | None` syntax). Web deps are only in `web/package.json`.

## Config (`.env` + `.setting`, both KEY=VALUE, loaded by `load_env_files()` in `config.py`)

- **Secrets live in `.env`**: `DISCORD_TOKEN`, `RGA_DATABASE_URL`,
  `RGA_TEST_DATABASE_URL`, `RGA_JEV_API_KEY`, `RGA_TODO_BASE_URL`,
  `RGA_TODO_LIST_TOKEN`, `RGA_ANALYTICS_DATABASE_URL`. **Deployment-specific
  settings live in `.setting`**: everything else below. Templates:
  `.env.example` / `.setting.example` (`.env`, `.env.local`, and `.setting` are
  gitignored).
- Load order matters: OS environment variables win over both files, and
  `.setting` wins over `.env` for duplicated keys (don't duplicate keys).
  Missing files are fine; required keys missing → startup error.
- Required: `DISCORD_TOKEN` (in `.env`), `RGA_TICKET_CATEGORY_IDS`.
  `RGA_REMINDER_TRIGGER_TEXT` is required only when `RGA_REMINDER_CANCEL_TRIGGER`
  is `keyword`.
- Optional: `RGA_EXCLUDED_CHANNEL_IDS`; interval via `RGA_REMINDER_VALUE`
  (default `14`) + `RGA_REMINDER_UNIT` (`seconds|minutes|hours|days|weeks`,
  default `days`).
- Cancel condition: `RGA_REMINDER_CANCEL_TRIGGER` (`image` default | `keyword`,
  mutually exclusive). `image` cancels on a user message with an image file
  attachment; `keyword` cancels on an exact match of `RGA_REMINDER_TRIGGER_TEXT`
  (comma-separated; required only in `keyword` mode, ignored otherwise).
- Destination: `RGA_REMINDER_TARGET` (`ticket` default | `operations` | `both`),
  `RGA_OPERATIONS_CHANNEL_ID` (required for `operations`/`both`; also the failure
  notification target), `RGA_OPERATIONS_MENTION_ROLE_ID` or
  `RGA_OPERATIONS_MENTION_USER_ID` (mutually exclusive).
- Application image notifications can be routed per ticket category via
  `RGA_APPLICATION_NOTIFY_CHANNELS` (`category_id:channel_id` pairs, comma
  separated; duplicate categories rejected; unmapped categories fall back to
  `RGA_OPERATIONS_CHANNEL_ID`). The 14-day operations reminder and failure
  notifications always use `RGA_OPERATIONS_CHANNEL_ID`.
- Retry policy: `RGA_RETRY_BASE_SECONDS` (60), `RGA_RETRY_MAX_SECONDS` (21600),
  `RGA_RETRY_MAX_ATTEMPTS` (6).
- Lectures: `RGA_LECTURE_ROLE_IDS` (comma-separated; empty = administrators only),
  `RGA_LECTURE_REMINDER_MINUTES` (default 15), `RGA_LECTURE_ANNOUNCE_CHANNEL_ID`
  (default `/lecture create` post target; per-lecture override allowed).
- TodoTodo: `RGA_TODO_BASE_URL` + `RGA_TODO_LIST_TOKEN` (both in `.env`; set
  together or the integration stays off — a half-configured state is a config
  error), `RGA_TODO_ROLE_IDS` (comma-separated; empty = administrators only),
  `RGA_TODO_EXCLUDED_USER_IDS` (comma-separated; may not run `/todo decide`
  and dropped from the threshold denominator), `RGA_TODO_DECIDE_CHANNELS`
  (`category_id:channel_id` pairs, comma separated; the only channels from
  which `/todo decide` may run, one per category; unset = the command is
  disabled everywhere), `RGA_TODO_REMIND_CHANNEL_ID` (single channel for the
  daily deadline reminder; unset = reminder off), `RGA_TODO_REMIND_TIME`
  (`HH:MM` JST, default 19:00).
- Meeting log: `RGA_GEMINI_API_KEY` (in `.env`; unset = `/meeting-log` is not
  synced at all — the same gate as the TodoTodo integration),
  `RGA_GEMINI_MODEL` (default `gemini-2.5-flash`), `RGA_MEETING_LOG_ROLE_IDS`
  (comma-separated; empty = administrators only, command hidden from others
  via `default_permissions(administrator=True)`; set = visible to all but
  runtime role check), `RGA_MEETING_LOG_WINDOW_HOURS` (default 72),
  `RGA_MEETING_LOG_AUTO_SOURCE` (comma-separated source channel IDs;
  empty = no periodic runs), `RGA_MEETING_LOG_AUTO_POST_CHANNEL_ID`
  (single post channel; unset with sources set = periodic runs log an
  error and post nothing), `RGA_MEETING_LOG_AUTO_CRON` (5-field cron in
  JST, default `0 19 */3 * *` = every 3 days at 19:00).
- Activity analytics (Phase 7): enabled only when `RGA_ANALYTICS_DATABASE_URL`
  (in `.env`, separate analytics PostgreSQL/Neon DB — never the bot's main DB)
  **and** `RGA_ACTIVITY_GUILD_ID` (`.setting`) are both set; URL without guild
  ID is a startup config error. `RGA_ANNOUNCE_CHANNEL_ID` (unset = no
  announcement recording, `/activity announcements` errors, `/activity day`
  shows no announcements), `RGA_ACTIVITY_ROLE_IDS` (comma-separated; empty =
  administrators only), `RGA_ACTIVITY_EXCLUDED_CHANNEL_IDS` (comma-separated;
  excludes channels and their child threads from activity only — announcement
  channel body announcements/reactions/deletes/startup sync and backfill still
  work when that channel is excluded). Target guild is fixed by
  `RGA_ACTIVITY_GUILD_ID`; `/activity` is only registered when analytics is
  enabled and rejects other guilds/DMs.
- Web dashboard env vars (Vercel / `web/.env.example`, all 7 required):
  `RGA_ANALYTICS_DATABASE_URL` (use a read-only DB role where possible),
  `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_GUILD_ID`,
  `DISCORD_ALLOWED_ROLE_IDS` (comma-separated, at least one required),
  `SESSION_SECRET`, `APP_ORIGIN`. Missing/blank values fail fast listing only
  variable names; `SESSION_SECRET` must be >=32 chars and `APP_ORIGIN` must be
  an `http(s)://` origin with no trailing slash. Discord OAuth2 redirect URL is
  `<APP_ORIGIN>/auth/callback`; scope is `identify guilds.members.read`.
- Legacy vars still read: `RGA_TICKET_CATEGORY_ID`, `RGA_REMINDER_DAYS`.
- Hot reload: while running, `main.py` polls `.setting` every 5 seconds
  (`CONFIG_RELOAD_POLL_SECONDS`) via `SettingsReloader` in `config.py`.
  `ReloadableConfig` exposes the current frozen `Config` to components, and
  `RGAAssistant.reload_config_if_changed()` applies it. Only `.setting` is
  re-read; `.env` and OS environment are snapshotted at startup (priority
  preserved: OS env > `.setting` > `.env`). A changed file is validated first;
  invalid config logs an error and keeps the old config (the invalid text is
  remembered so it is not retried until the file changes). Startup-only fields
  (`STARTUP_ONLY_CONFIG_FIELDS`: Discord token, main/analytics DB URLs,
  activity guild ID, TodoTodo base URL/token, webhook port, Gemini API key)
  and runtime-locked fields (settings of features disabled at startup such as
  TodoTodo, meeting log, analytics, GitHub webhook; plus Todo webhook secret
  when no webhook server is running) keep old values and are reported in
  `restart_required_fields` (logged as warning; values never logged). Changes
  to enabled features apply live, except `ReminderDatabase`/`TodoDatabase`
  retry/reminder attributes and `GeminiClient` model/key are explicitly
  refreshed by `_apply_runtime_config()`. Adding `RGA_MEETING_LOG_AUTO_SOURCE`
  while the meeting client exists starts `MeetingLogScheduler`; newly added
  sources baseline at the reload time and wait for the next cron occurrence.
  `github.py` ignores pushes with 200 when the notify channel is cleared by a
  reload. Hot reload itself needs one restart on first deployment.
- Invalid config exits with a message. Discord **Message Content Intent** and
  **Server Members Intent** must be
  enabled in the Developer Portal (Message Content is needed because the cancel
  trigger reads attachments, which Discord strips without it; Server Members is
  needed for the `/todo decide` threshold counting), otherwise `client.run`
  raises
  `PrivilegedIntentsRequired` (caught and logged in Japanese).
- Don't read `.env` or `.setting` (real per-deployment files); use
  `.env.example` / `.setting.example` as reference.

## Behavior gotchas

- Reminders are registered on bot startup (`on_ready` scan), channel create, and
  channel update that moves a channel into a monitored category. There is **no
  periodic re-scan**.
- Due time = `channel.created_at` + interval. Stored as `TIMESTAMPTZ` (UTC),
  computed and displayed in JST (UTC+9 hardcoded as `JST` in `main.py`). psycopg
  returns aware `datetime` objects; don't call `datetime.fromisoformat` on them.
- Two-level state. `ticket_reminders.status` is the overall lifecycle:
  `pending → sent|cancelled` (`sending` is legacy/unused). Per-destination state
  lives in `reminder_deliveries` (primary key `channel_id`+`target`):
  `pending → sending → sent|cancelled|error`.
- `claim_due` runs in a transaction with `SELECT ... FOR UPDATE SKIP LOCKED` and
  flips delivery `pending→sending` to
  prevent double sends; `initialize()` resets stuck `sending→pending` on startup.
  A reminder becomes `sent` only once every delivery is `sent` (an `error`
  delivery keeps the reminder `pending` so it can be retried).
- Failure handling is in `fail_delivery`: transient failures back off
  (`base × 2^(attempts-1)`, capped) and retry; permanent ones (`Forbidden`,
  missing channel) go straight to `error` after `retry_max_attempts`. `error`
  deliveries are reset by `python -m tools.retry`.
- Deliveries are created per `target` at **registration time**, so changing
  `RGA_REMINDER_TARGET` only affects newly registered tickets.
- `register` is `INSERT ... ON CONFLICT (channel_id) DO NOTHING`: re-registering an
  existing channel
  (cancelled, sent, or pending) does NOT create or restore a reminder. This is
  load-bearing for the startup/rescan paths. There is **no reopen support**: a
  closed ticket is not reopened; a new ticket is expected instead.
- `reminder_loop` ticks every 5s, so sends can be up to ~5s late.
- Cancellation is selected by `RGA_REMINDER_CANCEL_TRIGGER` and applies at cancel
  check time (mode changes affect already-registered tickets' future checks).
  `image`: a user message with a file attachment whose `content_type` starts with
  `image/` cancels the pending reminder; URL-embed images and stickers don't
  count. `keyword`: an exact, case-sensitive match of any keyword in
  `RGA_REMINDER_TRIGGER_TEXT` (comma-separated, one or more). In both modes bot
  and webhook messages (Ticket Tool postings) are ignored, and the ticket embed
  wording (`build_ticket_reminder_embed`) and `/rga help` text switch with the
  mode. Message Content Intent must stay enabled — Discord strips attachments
  from MESSAGE_CREATE without it.
- Lecture reminders are sent only **before** the start (`RGA_LECTURE_REMINDER_MINUTES`).
  `lectures.reminder_status` is `pending → sending → sent|expired|cancelled`;
  `status` is `scheduled|cancelled`. `claim_due` runs in a transaction and also
  expires `pending|sending` reminders whose `starts_at` has passed, so a restart
  past the start never sends a late reminder. Transient failures retry after 60s
  until the start; permanent ones expire. `initialize()` resets stuck
  `sending→pending`.
- Lecture edits recompute `reminder_due_at` only when `starts_at` changes; an
  already-`sent` reminder stays `sent` (no duplicate). `/lecture list` is public;
  other lecture subcommands require `RGA_LECTURE_ROLE_IDS` (or administrator).
  Lecture messages use JST `YYYY/MM/DD HH:MM` input/output; timestamps stored UTC.
- TodoTodo (Phase 5): enabled only when both `RGA_TODO_BASE_URL` and
  `RGA_TODO_LIST_TOKEN` are set. On startup the bot joins the list as the
  member `RGA Assistant` (cached `assistant_user_id`, joined lazily when
  missing). An application image detection registers **one** TodoTodo item per
  ticket (`register_todo` is `ON CONFLICT DO NOTHING`; immediate attempt plus a
  60s retry loop). `ticket_todos.status` is `pending → registered|error`
  (attempts/`next_attempt_at` backoff like deliveries; both tables cascade from
  `ticket_reminders`, so `tools.purge` removes them together). Client-level
  retries: 5xx and network errors get 3 attempts with 1s/2s backoff; 4xx fails
  immediately. `/todo decide <ticket channel> (choice 承認/却下)` requires
  `RGA_TODO_ROLE_IDS`
  (or administrator); excluded users (`RGA_TODO_EXCLUDED_USER_IDS`, `.setting`,
  comma-separated) may not run it at all and are dropped from the threshold
  denominator. It runs ONLY from the per-category channel configured in
  `RGA_TODO_DECIDE_CHANNELS` (never inside the ticket); the settle target is
  the required `ticket` channel parameter (concurrent applications), and
  responses/memos name the ticket. When decide roles are configured,
  completion is majority rule:
  approval and reject are tallied separately (GROUP BY in
  `TodoDatabase.decision_tallies`) and whichever side reaches
  `decide_threshold(holders)` = ceil(role holders − excluded / 2, min 1) PATCHes
  `status=done` once (guarded by the `decided` flag); holders come from
  `guild.members` (needs `Intents.members` — Server Members Intent) with bots
  skipped. Without decide roles the first decision settles immediately.
  Every accepted decision appends an append-only memo (承認/却下の別・
  判断人数・実行者; a changed decision is recorded as 却下から承認に変更
  style, threshold mode shows 判断人数 as X/Y). Re-running the same decision
  replies 「もう判定しました」 and touches nothing. Decisions are stored in
  `ticket_todo_decisions` (PK channel+user, last-write-wins) and 判断人数
  counts distinct judges. **The list token is in every API URL — never log
  URLs or raw aiohttp exception messages.**
- TodoTodo deadline reminder (`TodoReminderScheduler`, 60s loop): when
  `RGA_TODO_REMIND_CHANNEL_ID` is set, once a day at `RGA_TODO_REMIND_TIME`
  (JST) it GETs the list with `remind_as_of=<JST today YYYY-MM-DD>`
  (`TodoTodoClient.list_todos(remind_as_of=...)`) and posts the deadline
  digest embed to that channel. The TodoTodo API filters to non-done todos
  whose JST deadline is `remind_as_of + 1 day` or before `remind_as_of`
  (tomorrow/overdue); `users` remain unfiltered. `collect_deadline_reminders()`
  remains as a client-side safety filter. New-todo detection
  is webhook-driven: `POST /webhook/todotodo` receives `todo.created`
  events, verifies `X-Todo-Signature-256` (HMAC-SHA256 with
  `RGA_TODO_WEBHOOK_SECRET` when configured), deduplicates via `todo_seen_todos`
  (`TodoDatabase.claim_new_todos`), and announces with `build_new_todo_embed`.
  Set the shared webhook port (`RGA_WEBHOOK_PORT`, legacy alias
  `RGA_TODO_WEBHOOK_PORT`) to enable the webhook receiver
  (`RGA_TODO_WEBHOOK_SECRET` is optional; when unset, signature verification is skipped). The digest's last-sent date is in-memory; a restart after
  the send time can repost it once. Including 役員/管理者ロール mentions in these
  notifications is gated by `TodoDatabase.mention_enabled` /
  `set_mention_enabled` (stored in `todo_settings`, default off) toggled by
  `/todo mention` (same permission as decide; excluded users may not run it).
- GitHub push notifications (`github.py`): enabled when
  `RGA_GITHUB_NOTIFY_CHANNEL_ID` and the shared webhook port are set;
  `POST /webhook/github` handles `push` events only (`ping` → 200 pong, other
  events ignored). Verifies `X-Hub-Signature-256` with
  `RGA_GITHUB_WEBHOOK_SECRET` when set (unset = signature check skipped with a
  warning). `RGA_GITHUB_REPOS` is a case-insensitive `owner/repo` allowlist
  (empty = accept every repo). Dedupes `X-GitHub-Delivery` in memory (500
  entries); Discord send failures return 500 so GitHub retries. Embeds list up
  to 8 commits, branch, actor, and compare link; mentions are disabled and
  messages are sent silently (`silent=True`, no notification).
- Meeting log (`/meeting-log`, Phase 6): enabled only when `RGA_GEMINI_API_KEY`
  is set; the command is added to the tree from a
  `build_meeting_log_command(config, database, gemini)` factory. Window is
  the last `config.meeting_log_window` (default 72h) of the channel
  (`now - window` when there is no log or the latest log is older than the
  window, `latest.covered_until` otherwise). Periodic runs
  (`MeetingLogScheduler`, started from `main.py` only when the Gemini key
  is set and auto sources are configured) run at times matching
  `config.meeting_log_cron` (5-field cron via `cron_schedule.CronSchedule`,
  JST; default `0 19 */3 * *`). The first tick baselines each source to the
  previous occurrence, so occurrences before startup are not caught up and
  the first run is the next cron time; successful runs advance the handled
  occurrence, and failed/empty runs stay due for retry. They collect from
  the source channel and post
  to `meeting_log_auto_post_channel_id` (unset = logged error, no
  fallback post), while `record(...)` stays keyed to the source channel
  and the previous-log jump link points at the post channel. Failed or
  empty periodic runs retry no sooner than 1h later (in-memory only). Collection reads
  up to 1000 messages via `channel.history(limit=1000, before=now)` and drops
  anything at or before `since`; bots and blank messages are filtered by
  `collectable_entries`, bodies are cut to 500 chars per line
  (`format_messages`, no ellipsis — chunk math counts exact characters). With
  0 collected lines it replies ephemeral and writes nothing, so the same
  window is re-covered next run. If the joined text exceeds 25,000 chars the
  flow splits into ~20,000-char chunks (message boundaries only) and runs one
  extraction call per chunk plus a merge call with the previous summary; any
  `GeminiError` aborts everything (no post, no INSERT). An all-empty
  extraction replies 「真面目な話題が見つかりませんでした。」 without writing.
  Successful runs post ONE public embed via `channel.send` (not followup) and
  then `record(...)` the summary JSON into `meeting_logs` (`covered_until` =
  newest collected message time); `psycopg.Error` on record is only logged.
  Concurrency is serialized per channel with a module-level
  `_CHANNEL_LOCKS: dict[int, asyncio.Lock]` (process-memory only, no DB
  marker). The Gemini client retries 5xx, 429 and network errors 5× with
  2s/4s/8s/16s backoff (capped at 30s) and 60s timeout; other 4xx fails
  immediately; URLs and the API key are never logged — only statuses or
  exception class names. `meeting_logs` rows are NOT
  purged by `tools.purge` and are not part of `tools.migrate_sqlite`.
- Activity analytics (Phase 7, `analytics.py` / `analytics_database.py`):
  analytics uses its own `AsyncConnectionPool` on `RGA_ANALYTICS_DATABASE_URL`
  (separate DB from the bot's `RGA_DATABASE_URL`; opened in `setup_hook` and
  closed in `close`; open/initialize failure logs only the exception class name,
  closes the pool, leaves analytics disabled, and never blocks bot startup;
  analytics tables are not touched by `tools.purge` or
  `tools.migrate_sqlite`). Only message **metadata** is stored — never message
  bodies; announcements store a 120-char excerpt of the first non-empty line
  (whitespace collapsed, `…` on truncation). Activity counts only normal human
  messages (`default` / `reply` / `thread_starter_message`; bots and webhooks
  excluded) in `RGA_ACTIVITY_GUILD_ID`, in non-excluded channels for activity
  only (excluded parent also excludes child threads). Announcements record ONLY top-level
  messages in the `RGA_ANNOUNCE_CHANNEL_ID` channel body (threads under it are
  activity, not announcements) — bot/webhook posts ARE included as
  announcements; an excluded announcement-channel body still records
  announcements/reactions/deletes (exclusion applies only to activity);
  reactions are recorded only for non-bot humans on that
  channel body (`emoji` key is the unicode char or `name:id` for custom
  emoji). Raw events: `on_raw_reaction_add/remove`, `on_raw_message_delete`
  (sets `announcements.deleted_at`; deleted announcements are excluded from
  lists/counts), `on_member_update` (display-name refresh). `on_ready` syncs
  announcements (and their reactions) from the last 30 days (max 1000 messages);
  `online` message processing runs existing ticket/application handling first
  and analytics afterward in `finally`. Tracker failures are caught and logged
  and never break existing bot features. All day boundaries are JST; a
  **regular** is a user with >=10 distinct active JST days in the last 30 days
  (today inclusive, `today-29..today`); average interval = `30 / active_days`
  rounded half-up (not banker's rounding) to one decimal (`null`/`-` when 0).
  `tools/backfill_activity.py` uses strict tracker calls and exits 1 on any
  DB write failure (with failure summary) as well as disabled config/guild/
  connection/init failures; it is idempotent and covers text channels + forum
  active/archived threads.
- Web dashboard (`web/`): all 7 env vars required (fail fast listing names
  only); OAuth2 scope `identify guilds.members.read`, redirect URI
  `<APP_ORIGIN>/auth/callback`, guild member roles checked against
  `DISCORD_ALLOWED_ROLE_IDS` (403 when no match); session is an HMAC-SHA256
  signed HttpOnly SameSite=Lax cookie valid 7 days (`Secure` when `APP_ORIGIN`
  starts with `https://`), OAuth `state` valid 10 min. `state` and session
  tokens are purpose-bound in the HMAC signing input so neither can be replayed
  as the other; session payload is the Discord numeric user ID (17-20 digits)
  validated on read; failed callback paths also clear the state cookie. Routes `/healthz`
  (unauthenticated `ok`), `/auth/login`, `/auth/callback`, `POST /auth/logout`,
  `/`, `/announcements`, `/regulars`, `/daily` (auth pages redirect to
  `/auth/login` and send `Cache-Control: no-store`; period `days=7|30|90|all`,
  default 30). Never log env values, tokens, or client secrets. `web/` is its
  own Node project; do not read `web/.env.local`.
- Commands are global-synced in `setup_hook`; invites need the
  `applications.commands` scope.
- psycopg's async connections refuse Windows' default `ProactorEventLoop`. Call
  `database.ensure_compatible_event_loop_policy()` **before** the loop starts
  (`main()`, the `tools/` CLIs, and the DB test modules do). Without it the pool
  times out at startup on Windows.
- DB-backed tests need a real PostgreSQL; there is no SQLite fallback. Rows are
  copied off the legacy SQLite file with `python -m tools.migrate_sqlite`.
- User-facing strings, README, and spec are Japanese — keep them Japanese.
