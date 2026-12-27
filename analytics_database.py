import json
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg_pool import AsyncConnectionPool


JST = timezone(timedelta(hours=9))
# Activity analytics aggregation starts at 2026-08-12 00:00 JST.
ANALYTICS_START_DATE = date(2026, 8, 12)
ANALYTICS_START_AT = datetime(2026, 8, 12, 0, 0, tzinfo=JST)


def clamp_analytics_start_date(start_date: date | None) -> date:
    """Return the effective JST start date, never earlier than the cutoff."""
    if start_date is None or start_date < ANALYTICS_START_DATE:
        return ANALYTICS_START_DATE
    return start_date


_CREATE_MESSAGES = """
CREATE TABLE IF NOT EXISTS messages (
    message_id BIGINT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    posted_at TIMESTAMPTZ NOT NULL
)
"""

_CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT PRIMARY KEY,
    display_name TEXT NOT NULL,
    avatar_url TEXT,
    updated_at TIMESTAMPTZ NOT NULL
)
"""

_ALTER_USERS_ADD_AVATAR_URL = """
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS avatar_url TEXT
"""

_CREATE_ANNOUNCEMENTS = """
CREATE TABLE IF NOT EXISTS announcements (
    message_id BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    author_id BIGINT NOT NULL,
    author_name TEXT NOT NULL,
    posted_at TIMESTAMPTZ NOT NULL,
    excerpt TEXT NOT NULL,
    deleted_at TIMESTAMPTZ,
    kind TEXT NOT NULL DEFAULT 'announcement',
    language TEXT NOT NULL DEFAULT 'ja'
)
"""

_ALTER_ANNOUNCEMENTS_ADD_KIND = """
ALTER TABLE announcements
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'announcement'
"""

_ALTER_ANNOUNCEMENTS_ADD_LANGUAGE = """
ALTER TABLE announcements
    ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'ja'
"""

_CREATE_ANNOUNCEMENT_REACTIONS = """
CREATE TABLE IF NOT EXISTS announcement_reactions (
    message_id BIGINT NOT NULL
        REFERENCES announcements (message_id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    emoji TEXT NOT NULL,
    PRIMARY KEY (message_id, user_id, emoji)
)
"""

_CREATE_MESSAGES_POSTED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_messages_posted_at
    ON messages (posted_at)
"""

_CREATE_MESSAGES_USER_POSTED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_messages_user_posted_at
    ON messages (user_id, posted_at)
"""

_CREATE_MESSAGES_CHANNEL_POSTED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_messages_channel_posted_at
    ON messages (channel_id, posted_at)
"""

_CREATE_ANNOUNCEMENTS_KIND_POSTED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_announcements_kind_posted_at
    ON announcements (kind, posted_at)
"""

_CREATE_ANNOUNCEMENTS_KIND_LANGUAGE_POSTED_AT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_announcements_kind_language_posted_at
    ON announcements (kind, language, posted_at)
"""

_SCHEMA_STATEMENTS = (
    _CREATE_MESSAGES,
    _CREATE_USERS,
    _ALTER_USERS_ADD_AVATAR_URL,
    _CREATE_ANNOUNCEMENTS,
    _ALTER_ANNOUNCEMENTS_ADD_KIND,
    _ALTER_ANNOUNCEMENTS_ADD_LANGUAGE,
    _CREATE_ANNOUNCEMENT_REACTIONS,
    _CREATE_MESSAGES_POSTED_AT_INDEX,
    _CREATE_MESSAGES_USER_POSTED_AT_INDEX,
    _CREATE_MESSAGES_CHANNEL_POSTED_AT_INDEX,
    _CREATE_ANNOUNCEMENTS_KIND_POSTED_AT_INDEX,
    _CREATE_ANNOUNCEMENTS_KIND_LANGUAGE_POSTED_AT_INDEX,
)


class AnalyticsDatabase:
    """PostgreSQL access layer for the activity analytics database.

    This database is separate from the main bot database. It stores message
    metadata only (never message bodies), announcement excerpts, and human
    reactions. All timestamps are stored as ``TIMESTAMPTZ`` (UTC).
    """

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def initialize(self) -> None:
        async with self.pool.connection() as connection:
            for statement in _SCHEMA_STATEMENTS:
                await connection.execute(statement)

    async def upsert_user(
        self,
        user_id: int,
        display_name: str,
        avatar_url: str | None = None,
    ) -> None:
        async with self.pool.connection() as connection:
            await self._upsert_user(
                connection,
                user_id,
                display_name,
                self._now(),
                avatar_url=avatar_url,
            )

    async def update_user_display_name(
        self,
        user_id: int,
        display_name: str,
        avatar_url: str | None = None,
    ) -> None:
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                UPDATE users
                SET display_name = %s,
                    avatar_url = COALESCE(%s, avatar_url),
                    updated_at = %s
                WHERE user_id = %s
                """,
                (display_name, avatar_url, self._now(), user_id),
            )

    async def record_message(
        self,
        *,
        message_id: int,
        guild_id: int,
        channel_id: int,
        user_id: int,
        posted_at: datetime,
    ) -> None:
        posted_at = posted_at.astimezone(timezone.utc)
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO messages
                    (message_id, guild_id, channel_id, user_id, posted_at)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (message_id) DO NOTHING
                """,
                (message_id, guild_id, channel_id, user_id, posted_at),
            )

    async def record_announcement(
        self,
        *,
        message_id: int,
        channel_id: int,
        author_id: int,
        author_name: str,
        posted_at: datetime,
        excerpt: str,
        kind: str = "announcement",
        language: str = "ja",
    ) -> None:
        posted_at = posted_at.astimezone(timezone.utc)
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO announcements
                    (message_id, channel_id, author_id, author_name,
                     posted_at, excerpt, kind, language)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (message_id) DO NOTHING
                """,
                (
                    message_id,
                    channel_id,
                    author_id,
                    author_name,
                    posted_at,
                    excerpt,
                    kind,
                    language,
                ),
            )

    async def add_reaction(
        self,
        *,
        message_id: int,
        user_id: int,
        emoji: str,
        display_name: str | None = None,
    ) -> None:
        async with self.pool.connection() as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    "SELECT 1 FROM announcements WHERE message_id = %s",
                    (message_id,),
                )
                if await cursor.fetchone() is None:
                    return
                if display_name is not None:
                    await self._upsert_user(
                        connection, user_id, display_name, self._now()
                    )
                await connection.execute(
                    """
                    INSERT INTO announcement_reactions
                        (message_id, user_id, emoji)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (message_id, user_id, emoji) DO NOTHING
                    """,
                    (message_id, user_id, emoji),
                )

    async def remove_reaction(
        self,
        *,
        message_id: int,
        user_id: int,
        emoji: str,
    ) -> None:
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                DELETE FROM announcement_reactions
                WHERE message_id = %s AND user_id = %s AND emoji = %s
                """,
                (message_id, user_id, emoji),
            )

    async def replace_announcement_reactions(
        self,
        message_id: int,
        reactions: Sequence[tuple[int, str, str]],
    ) -> None:
        now = self._now()
        async with self.pool.connection() as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    "SELECT 1 FROM announcements WHERE message_id = %s",
                    (message_id,),
                )
                if await cursor.fetchone() is None:
                    return
                for user_id, _emoji, display_name in reactions:
                    await self._upsert_user(connection, user_id, display_name, now)
                await connection.execute(
                    "DELETE FROM announcement_reactions WHERE message_id = %s",
                    (message_id,),
                )
                for user_id, emoji, _display_name in reactions:
                    await connection.execute(
                        """
                        INSERT INTO announcement_reactions
                            (message_id, user_id, emoji)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (message_id, user_id, emoji) DO NOTHING
                        """,
                        (message_id, user_id, emoji),
                    )

    async def mark_announcement_deleted(self, message_id: int) -> None:
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                UPDATE announcements
                SET deleted_at = %s
                WHERE message_id = %s AND deleted_at IS NULL
                """,
                (self._now(), message_id),
            )

    async def fetch_period_summary(
        self,
        guild_id: int,
        start_date: date,
        end_date: date,
    ) -> dict[str, Any]:
        start_date = clamp_analytics_start_date(start_date)
        params = (guild_id, start_date, end_date)
        async with self.pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT
                    COUNT(*) AS message_count,
                    COUNT(DISTINCT user_id) AS active_users
                FROM messages
                WHERE guild_id = %s
                  AND posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')
                  AND posted_at < (
                      (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
                  )
                """,
                params,
            )
            totals = await cursor.fetchone()
            cursor = await connection.execute(
                """
                SELECT
                    (posted_at AT TIME ZONE 'Asia/Tokyo')::date AS day,
                    COUNT(*) AS message_count
                FROM messages
                WHERE guild_id = %s
                  AND posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')
                  AND posted_at < (
                      (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
                  )
                GROUP BY day
                ORDER BY message_count DESC, day ASC
                LIMIT 1
                """,
                params,
            )
            top = await cursor.fetchone()
        top_day = top["day"] if top is not None else None
        top_day_message_count = (
            int(top["message_count"]) if top is not None else 0
        )
        return {
            "message_count": int(totals["message_count"]),
            "active_users": int(totals["active_users"]),
            "top_day": top_day,
            "top_day_message_count": top_day_message_count,
        }

    async def fetch_message_ranking(
        self,
        guild_id: int,
        start_date: date,
        end_date: date,
        *,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        start_date = clamp_analytics_start_date(start_date)
        query = """
            SELECT
                m.user_id AS user_id,
                COALESCE(u.display_name, m.user_id::text) AS display_name,
                u.avatar_url AS avatar_url,
                COUNT(*) AS message_count
            FROM messages AS m
            LEFT JOIN users AS u ON u.user_id = m.user_id
            WHERE m.guild_id = %s
              AND m.posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')
              AND m.posted_at < (
                  (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
              )
            GROUP BY m.user_id, u.display_name, u.avatar_url
            ORDER BY message_count DESC, m.user_id ASC
        """
        params: tuple[Any, ...] = (guild_id, start_date, end_date)
        if limit is not None:
            query += " LIMIT %s"
            params += (limit,)
        async with self.pool.connection() as connection:
            cursor = await connection.execute(query, params)
            rows = await cursor.fetchall()
        return [
            {
                "user_id": int(row["user_id"]),
                "display_name": row["display_name"],
                "avatar_url": row["avatar_url"],
                "message_count": int(row["message_count"]),
            }
            for row in rows
        ]

    async def fetch_day_activity(
        self,
        guild_id: int,
        day: date,
    ) -> dict[str, Any]:
        if day < ANALYTICS_START_DATE:
            return {"message_count": 0, "active_users": 0}
        async with self.pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT
                    COUNT(*) AS message_count,
                    COUNT(DISTINCT user_id) AS active_users
                FROM messages
                WHERE guild_id = %s
                  AND posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')
                  AND posted_at < (
                      (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
                  )
                """,
                (guild_id, day, day),
            )
            row = await cursor.fetchone()
        return {
            "message_count": int(row["message_count"]),
            "active_users": int(row["active_users"]),
        }

    async def fetch_announcements(
        self,
        guild_id: int,
        start_date: date | None,
        end_date: date,
        *,
        limit: int | None = None,
        order: str = "newest",
        kind: str = "announcement",
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch grouped announcements of one kind for the JST period.

        ``announcements`` belongs to the single configured activity guild and
        has no ``guild_id`` column; ``guild_id`` is accepted for interface
        consistency and does not filter the query. ``kind`` separates regular
        announcements from event announcements and ``language`` optionally
        restricts to one language tab. Consecutive posts in the same channel
        within one hour are merged: the representative is the first post and
        reaction counts are summed across the group.
        """
        if order not in ("newest", "reactions"):
            raise ValueError("order must be 'newest' or 'reactions'.")
        async with self.pool.connection() as connection:
            return await self._fetch_announcements(
                connection,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                order=order,
                kind=kind,
                language=language,
            )

    async def fetch_announcements_for_day(
        self,
        guild_id: int,
        day: date,
        *,
        kind: str = "announcement",
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch grouped announcements of one kind on a JST day, oldest first."""
        async with self.pool.connection() as connection:
            return await self._fetch_announcements(
                connection,
                start_date=day,
                end_date=day,
                limit=None,
                order="oldest",
                kind=kind,
                language=language,
            )

    @staticmethod
    async def _fetch_announcements(
        connection: Any,
        *,
        start_date: date | None,
        end_date: date,
        limit: int | None,
        order: str,
        kind: str,
        language: str | None,
    ) -> list[dict[str, Any]]:
        effective_start = clamp_analytics_start_date(start_date)
        # The lower bound is shared by the tracked CTE (so grouping never
        # chains across the cutoff) and the representative filter. Append
        # values in placeholder order: tracked CTE first, then filtered.
        tracked_conditions = ["a.deleted_at IS NULL", "a.kind = %s"]
        params: list[Any] = [kind]
        if language is not None:
            tracked_conditions.append("a.language = %s")
            params.append(language)
        tracked_conditions.append(
            "a.posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')"
        )
        params.append(effective_start)
        filter_conditions = [
            "r.posted_at < ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
            "r.posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')",
        ]
        params.append(end_date)
        params.append(effective_start)
        order_clauses = {
            "newest": "f.posted_at DESC, f.message_id DESC",
            "reactions": (
                "unique_reactors DESC, reaction_count DESC, "
                "f.posted_at DESC, f.message_id DESC"
            ),
            "oldest": "f.posted_at ASC, f.message_id ASC",
        }
        query = f"""
            WITH tracked AS (
                SELECT
                    a.message_id,
                    a.channel_id,
                    a.posted_at,
                    a.author_name,
                    a.excerpt,
                    CASE
                        WHEN LAG(a.posted_at) OVER (
                            PARTITION BY a.channel_id
                            ORDER BY a.posted_at, a.message_id
                        ) IS NULL
                        OR a.posted_at - LAG(a.posted_at) OVER (
                            PARTITION BY a.channel_id
                            ORDER BY a.posted_at, a.message_id
                        ) > INTERVAL '1 hour'
                        THEN 1
                        ELSE 0
                    END AS starts_new_group
                FROM announcements AS a
                WHERE {' AND '.join(tracked_conditions)}
            ),
            sequenced AS (
                SELECT
                    t.message_id,
                    t.channel_id,
                    t.posted_at,
                    t.author_name,
                    t.excerpt,
                    SUM(t.starts_new_group) OVER (
                        PARTITION BY t.channel_id
                        ORDER BY t.posted_at, t.message_id
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS group_seq
                FROM tracked AS t
            ),
            representatives AS (
                SELECT DISTINCT ON (s.channel_id, s.group_seq)
                    s.channel_id,
                    s.group_seq,
                    s.message_id,
                    s.posted_at,
                    s.author_name,
                    s.excerpt
                FROM sequenced AS s
                ORDER BY s.channel_id, s.group_seq, s.posted_at, s.message_id
            ),
            filtered AS (
                SELECT
                    r.channel_id,
                    r.group_seq,
                    r.message_id,
                    r.posted_at,
                    r.author_name,
                    r.excerpt
                FROM representatives AS r
                WHERE {' AND '.join(filter_conditions)}
            ),
            group_stats AS (
                SELECT
                    s.channel_id,
                    s.group_seq,
                    COUNT(r.user_id) AS reaction_count,
                    COUNT(DISTINCT r.user_id) AS unique_reactors
                FROM sequenced AS s
                LEFT JOIN announcement_reactions AS r
                    ON r.message_id = s.message_id
                GROUP BY s.channel_id, s.group_seq
            )
            SELECT
                f.message_id,
                f.channel_id,
                f.posted_at,
                f.author_name,
                f.excerpt,
                COALESCE(gs.reaction_count, 0) AS reaction_count,
                COALESCE(gs.unique_reactors, 0) AS unique_reactors,
                COALESCE((
                    SELECT json_agg(x ORDER BY x.count DESC, x.emoji ASC)
                    FROM (
                        SELECT r2.emoji AS emoji, COUNT(*) AS count
                        FROM sequenced AS s2
                        JOIN announcement_reactions AS r2
                            ON r2.message_id = s2.message_id
                        WHERE s2.channel_id = f.channel_id
                          AND s2.group_seq = f.group_seq
                        GROUP BY r2.emoji
                    ) AS x
                ), '[]'::json) AS reactions
            FROM filtered AS f
            LEFT JOIN group_stats AS gs
                ON gs.channel_id = f.channel_id
               AND gs.group_seq = f.group_seq
            ORDER BY {order_clauses[order]}
        """
        if limit is not None:
            query += " LIMIT %s"
            params.append(limit)
        cursor = await connection.execute(query, tuple(params))
        rows = await cursor.fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            raw_reactions = row["reactions"]
            if isinstance(raw_reactions, str):
                try:
                    raw_reactions = json.loads(raw_reactions)
                except json.JSONDecodeError:
                    raw_reactions = []
            reactions = [
                {
                    "emoji": str(item["emoji"]),
                    "count": int(item["count"]),
                }
                for item in (raw_reactions or [])
                if isinstance(item, dict)
            ]
            reactions.sort(key=lambda item: (-item["count"], item["emoji"]))
            results.append(
                {
                    "message_id": int(row["message_id"]),
                    "channel_id": int(row["channel_id"]),
                    "posted_at": row["posted_at"],
                    "author_name": row["author_name"],
                    "excerpt": row["excerpt"],
                    "reaction_count": int(row["reaction_count"]),
                    "unique_reactors": int(row["unique_reactors"]),
                    "reactions": reactions,
                }
            )
        return results

    @staticmethod
    async def _upsert_user(
        connection: Any,
        user_id: int,
        display_name: str,
        now: datetime,
        *,
        avatar_url: str | None = None,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO users (user_id, display_name, avatar_url, updated_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                avatar_url = COALESCE(EXCLUDED.avatar_url, users.avatar_url),
                updated_at = EXCLUDED.updated_at
            """,
            (user_id, display_name, avatar_url, now),
        )

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)
