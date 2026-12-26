from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg_pool import AsyncConnectionPool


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
    updated_at TIMESTAMPTZ NOT NULL
)
"""

_CREATE_ANNOUNCEMENTS = """
CREATE TABLE IF NOT EXISTS announcements (
    message_id BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    author_id BIGINT NOT NULL,
    author_name TEXT NOT NULL,
    posted_at TIMESTAMPTZ NOT NULL,
    excerpt TEXT NOT NULL,
    deleted_at TIMESTAMPTZ
)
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

_SCHEMA_STATEMENTS = (
    _CREATE_MESSAGES,
    _CREATE_USERS,
    _CREATE_ANNOUNCEMENTS,
    _CREATE_ANNOUNCEMENT_REACTIONS,
    _CREATE_MESSAGES_POSTED_AT_INDEX,
    _CREATE_MESSAGES_USER_POSTED_AT_INDEX,
    _CREATE_MESSAGES_CHANNEL_POSTED_AT_INDEX,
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

    async def upsert_user(self, user_id: int, display_name: str) -> None:
        async with self.pool.connection() as connection:
            await self._upsert_user(connection, user_id, display_name, self._now())

    async def update_user_display_name(self, user_id: int, display_name: str) -> None:
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                UPDATE users
                SET display_name = %s, updated_at = %s
                WHERE user_id = %s
                """,
                (display_name, self._now(), user_id),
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
    ) -> None:
        posted_at = posted_at.astimezone(timezone.utc)
        async with self.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO announcements
                    (message_id, channel_id, author_id, author_name,
                     posted_at, excerpt)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (message_id) DO NOTHING
                """,
                (
                    message_id,
                    channel_id,
                    author_id,
                    author_name,
                    posted_at,
                    excerpt,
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

    async def count_regulars(self, guild_id: int, today: date) -> int:
        start_date = today - timedelta(days=29)
        async with self.pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM (
                    SELECT user_id
                    FROM messages
                    WHERE guild_id = %s
                      AND posted_at >= (
                          %s::timestamp AT TIME ZONE 'Asia/Tokyo'
                      )
                      AND posted_at < (
                          (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
                      )
                    GROUP BY user_id
                    HAVING COUNT(
                        DISTINCT (posted_at AT TIME ZONE 'Asia/Tokyo')::date
                    ) >= 10
                ) AS regulars
                """,
                (guild_id, start_date, today),
            )
            row = await cursor.fetchone()
        return int(row["count"])

    async def fetch_regulars(
        self,
        guild_id: int,
        today: date,
        *,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        start_date = today - timedelta(days=29)
        query = """
            SELECT
                m.user_id AS user_id,
                COALESCE(u.display_name, m.user_id::text) AS display_name,
                COUNT(
                    DISTINCT (m.posted_at AT TIME ZONE 'Asia/Tokyo')::date
                ) AS active_days,
                COUNT(*) AS message_count
            FROM messages AS m
            LEFT JOIN users AS u ON u.user_id = m.user_id
            WHERE m.guild_id = %s
              AND m.posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')
              AND m.posted_at < (
                  (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
              )
            GROUP BY m.user_id, u.display_name
            HAVING COUNT(
                DISTINCT (m.posted_at AT TIME ZONE 'Asia/Tokyo')::date
            ) >= 10
            ORDER BY active_days DESC, message_count DESC, m.user_id ASC
        """
        params: tuple[Any, ...] = (guild_id, start_date, today)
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
                "active_days": int(row["active_days"]),
                "message_count": int(row["message_count"]),
            }
            for row in rows
        ]

    async def fetch_day_activity(
        self,
        guild_id: int,
        day: date,
    ) -> dict[str, Any]:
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
    ) -> list[dict[str, Any]]:
        """Fetch announcements for the JST period.

        ``announcements`` belongs to the single configured activity guild and
        has no ``guild_id`` column; ``guild_id`` is accepted for interface
        consistency and does not filter the query.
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
            )

    async def fetch_announcements_for_day(
        self,
        guild_id: int,
        day: date,
    ) -> list[dict[str, Any]]:
        """Fetch announcements posted on a JST day, oldest first."""
        async with self.pool.connection() as connection:
            return await self._fetch_announcements(
                connection,
                start_date=day,
                end_date=day,
                limit=None,
                order="oldest",
            )

    @staticmethod
    async def _fetch_announcements(
        connection: Any,
        *,
        start_date: date | None,
        end_date: date,
        limit: int | None,
        order: str,
    ) -> list[dict[str, Any]]:
        conditions = [
            "a.deleted_at IS NULL",
            "a.posted_at < ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
        ]
        params: list[Any] = [end_date]
        if start_date is not None:
            conditions.append(
                "a.posted_at >= (%s::timestamp AT TIME ZONE 'Asia/Tokyo')"
            )
            params.append(start_date)
        order_clauses = {
            "newest": "a.posted_at DESC, a.message_id DESC",
            "reactions": (
                "reaction_count DESC, a.posted_at DESC, a.message_id DESC"
            ),
            "oldest": "a.posted_at ASC, a.message_id ASC",
        }
        query = f"""
            SELECT
                a.message_id,
                a.channel_id,
                a.posted_at,
                a.author_name,
                a.excerpt,
                COUNT(r.user_id) AS reaction_count,
                COUNT(DISTINCT r.user_id) AS unique_reactors
            FROM announcements AS a
            LEFT JOIN announcement_reactions AS r
                ON r.message_id = a.message_id
            WHERE {' AND '.join(conditions)}
            GROUP BY
                a.message_id, a.channel_id, a.posted_at,
                a.author_name, a.excerpt
            ORDER BY {order_clauses[order]}
        """
        if limit is not None:
            query += " LIMIT %s"
            params.append(limit)
        cursor = await connection.execute(query, tuple(params))
        rows = await cursor.fetchall()
        if not rows:
            return []
        message_ids = [int(row["message_id"]) for row in rows]
        cursor = await connection.execute(
            """
            SELECT message_id, emoji, COUNT(*) AS count
            FROM announcement_reactions
            WHERE message_id = ANY(%s)
            GROUP BY message_id, emoji
            """,
            (message_ids,),
        )
        reaction_rows = await cursor.fetchall()
        reactions_by_message: dict[int, list[dict[str, Any]]] = {
            message_id: [] for message_id in message_ids
        }
        for reaction_row in reaction_rows:
            reactions_by_message[int(reaction_row["message_id"])].append(
                {
                    "emoji": reaction_row["emoji"],
                    "count": int(reaction_row["count"]),
                }
            )
        for reactions in reactions_by_message.values():
            reactions.sort(key=lambda item: (-item["count"], item["emoji"]))
        return [
            {
                "message_id": int(row["message_id"]),
                "channel_id": int(row["channel_id"]),
                "posted_at": row["posted_at"],
                "author_name": row["author_name"],
                "excerpt": row["excerpt"],
                "reaction_count": int(row["reaction_count"]),
                "unique_reactors": int(row["unique_reactors"]),
                "reactions": reactions_by_message[int(row["message_id"])],
            }
            for row in rows
        ]

    @staticmethod
    async def _upsert_user(
        connection: Any,
        user_id: int,
        display_name: str,
        now: datetime,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO users (user_id, display_name, updated_at)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                updated_at = EXCLUDED.updated_at
            """,
            (user_id, display_name, now),
        )

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)
