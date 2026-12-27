import {
  ANALYTICS_START_DATE,
  bestPostingSlot,
  buildActivityHeatmap,
  jstDateTime,
  jstDateString,
} from "./analytics.js";
import type { AnnouncementLanguage, DateRange } from "./analytics.js";
import type {
  AnnouncementItem,
  AnnouncementsData,
  DailyData,
  DailyPoint,
  DataSource,
  EventsData,
  OverviewData,
  RankingData,
  RankingItem,
  Sql,
} from "./types.js";

const ANNOUNCEMENTS_PAGE_LIMIT = 100;
const LATEST_ANNOUNCEMENTS_LIMIT = 5;
const OVERVIEW_RANKING_LIMIT = 10;

type Row = Record<string, unknown>;

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

/** Effective JST start date, never earlier than the analytics cutoff. */
function effectiveStartDate(range: DateRange): string {
  if (range.startDate === null || range.startDate < ANALYTICS_START_DATE) {
    return ANALYTICS_START_DATE;
  }
  return range.startDate;
}

/** Shift a JST calendar date string (YYYY-MM-DD) by whole days. */
function addDays(date: string, delta: number): string {
  const [year, month, day] = date.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + delta));
  return `${shifted.getUTCFullYear()}-${pad2(shifted.getUTCMonth() + 1)}-${pad2(
    shifted.getUTCDate(),
  )}`;
}

function toIsoString(value: unknown): string {
  if (value instanceof Date) {
    return value.toISOString();
  }
  return new Date(String(value)).toISOString();
}

function parseReactions(value: unknown): { emoji: string; count: number }[] {
  let parsed: unknown = value;
  if (typeof parsed === "string") {
    try {
      parsed = JSON.parse(parsed);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(parsed)) {
    return [];
  }
  return parsed
    .filter(
      (entry): entry is Record<string, unknown> =>
        typeof entry === "object" && entry !== null,
    )
    .map((entry) => ({
      emoji: String(entry.emoji),
      count: Number(entry.count),
    }))
    .filter((entry) => Number.isFinite(entry.count))
    .sort((a, b) => {
      if (a.count !== b.count) {
        return b.count - a.count;
      }
      if (a.emoji === b.emoji) {
        return 0;
      }
      return a.emoji < b.emoji ? -1 : 1;
    });
}

export interface AnnouncementRow {
  message_id: string | number;
  channel_id: string | number;
  posted_at: string | Date;
  author_name: string;
  excerpt: string;
  reaction_count: string | number;
  unique_reactors: string | number;
  reactions?: unknown;
}

/** Map one aggregated announcements row to the web-facing item. */
export function toAnnouncementItem(
  row: AnnouncementRow,
  guildId: string,
): AnnouncementItem {
  const messageId = String(row.message_id);
  const channelId = String(row.channel_id);
  return {
    messageId,
    channelId,
    postedAt: toIsoString(row.posted_at),
    authorName: String(row.author_name),
    excerpt: String(row.excerpt),
    reactionCount: Number(row.reaction_count),
    uniqueReactors: Number(row.unique_reactors),
    reactions: parseReactions(row.reactions),
    url: `https://discord.com/channels/${guildId}/${channelId}/${messageId}`,
  };
}

export interface DailyPointInput {
  date: string;
  messageCount: number;
  activeUsers: number;
}

/**
 * Fill missing JST days with zeros. Fixed periods span startDate..endDate;
 * `all` spans the earliest supplied date through endDate (today), or returns
 * an empty array when there is no data.
 */
export function buildDailyPoints(
  rows: readonly DailyPointInput[],
  range: DateRange,
): DailyPoint[] {
  const byDate = new Map<string, DailyPoint>();
  for (const row of rows) {
    if (row.date > range.endDate) {
      continue;
    }
    byDate.set(row.date, {
      date: row.date,
      messageCount: row.messageCount,
      activeUsers: row.activeUsers,
    });
  }

  let startDate = effectiveStartDate(range);
  if (startDate > range.endDate) {
    return [];
  }

  const points: DailyPoint[] = [];
  let cursor = startDate;
  while (cursor <= range.endDate) {
    points.push(
      byDate.get(cursor) ?? {
        date: cursor,
        messageCount: 0,
        activeUsers: 0,
      },
    );
    cursor = addDays(cursor, 1);
  }
  return points;
}

function mapActivityRows(rows: readonly Row[]): DailyPointInput[] {
  return rows.map((row) => ({
    date: String(row.date),
    messageCount: Number(row.message_count),
    activeUsers: Number(row.active_users),
  }));
}

function toRankingItem(row: Row): RankingItem {
  const userId = String(row.user_id);
  const displayName =
    row.display_name === null || row.display_name === undefined
      ? userId
      : String(row.display_name);
  const avatarUrl =
    row.avatar_url === null || row.avatar_url === undefined || row.avatar_url === ""
      ? null
      : String(row.avatar_url);
  return {
    userId,
    displayName,
    avatarUrl,
    messageCount: Number(row.message_count),
    activeDays: Number(row.active_days),
  };
}

async function queryMessageSummary(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row> {
  const startDate = effectiveStartDate(range);
  const endDate = range.endDate;
  const rows = await sql`
    SELECT
      COUNT(*) AS message_count,
      COUNT(DISTINCT user_id) AS active_users
    FROM messages
    WHERE guild_id = ${guildId}
      AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND posted_at < (
        (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
  `;
  return rows[0] ?? { message_count: 0, active_users: 0 };
}

async function queryTopDay(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row | null> {
  const startDate = effectiveStartDate(range);
  const endDate = range.endDate;
  const rows = await sql`
    SELECT
      to_char(
        (posted_at AT TIME ZONE 'Asia/Tokyo')::date,
        'YYYY-MM-DD'
      ) AS day,
      COUNT(*) AS message_count
    FROM messages
    WHERE guild_id = ${guildId}
      AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND posted_at < (
        (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
    GROUP BY 1
    ORDER BY message_count DESC, day ASC
    LIMIT 1
  `;
  return rows[0] ?? null;
}

async function queryActivityRows(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row[]> {
  const startDate = effectiveStartDate(range);
  const endDate = range.endDate;
  return await sql`
    SELECT
      to_char(
        (posted_at AT TIME ZONE 'Asia/Tokyo')::date,
        'YYYY-MM-DD'
      ) AS date,
      COUNT(*) AS message_count,
      COUNT(DISTINCT user_id) AS active_users
    FROM messages
    WHERE guild_id = ${guildId}
      AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND posted_at < (
        (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
    GROUP BY 1
    ORDER BY 1
  `;
}

async function queryActivityHourly(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row[]> {
  const startDate = effectiveStartDate(range);
  const endDate = range.endDate;
  return await sql`
    SELECT
      (
        EXTRACT(
          ISODOW FROM (posted_at AT TIME ZONE 'Asia/Tokyo')
        )::int - 1
      ) AS weekday,
      FLOOR(
        EXTRACT(HOUR FROM (posted_at AT TIME ZONE 'Asia/Tokyo')) / 3
      )::int AS bucket,
      COUNT(*) AS message_count
    FROM messages
    WHERE guild_id = ${guildId}
      AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND posted_at < (
        (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
    GROUP BY 1, 2
  `;
}

const ANNOUNCEMENT_ORDER_CLAUSES = {
  newest: "f.posted_at DESC, f.message_id DESC",
  reactions:
    "unique_reactors DESC, reaction_count DESC, f.posted_at DESC, f.message_id DESC",
  oldest: "f.posted_at ASC, f.message_id ASC",
} as const;

type AnnouncementOrder = keyof typeof ANNOUNCEMENT_ORDER_CLAUSES;
type AnnouncementKind = "announcement" | "event";

/**
 * Fetch announcements of one kind with consecutive posts in the same channel
 * within one hour merged into one group. The representative is the first post
 * of the group; reaction counts and emoji tallies are summed across the group
 * and unique_reactors counts distinct users across all messages in the group.
 */
async function queryAnnouncementRows(
  sql: Sql,
  range: DateRange,
  order: AnnouncementOrder,
  limit: number | null,
  kind: AnnouncementKind,
  language: AnnouncementLanguage | null,
): Promise<AnnouncementRow[]> {
  const trackedConditions = ["a.deleted_at IS NULL", "a.kind = $2"];
  const params: unknown[] = [range.endDate, kind];
  if (language !== null) {
    params.push(language);
    trackedConditions.push(`a.language = $${params.length}`);
  }
  params.push(effectiveStartDate(range));
  const startPlaceholder = `$${params.length}`;
  trackedConditions.push(
    `a.posted_at >= (${startPlaceholder}::timestamp AT TIME ZONE 'Asia/Tokyo')`,
  );
  const filterConditions = [
    "r.posted_at < (($1::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
    `r.posted_at >= (${startPlaceholder}::timestamp AT TIME ZONE 'Asia/Tokyo')`,
  ];

  let text = `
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
      WHERE ${trackedConditions.join(" AND ")}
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
      WHERE ${filterConditions.join(" AND ")}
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
      COALESCE(
        (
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
        ),
        '[]'::json
      ) AS reactions
    FROM filtered AS f
    LEFT JOIN group_stats AS gs
      ON gs.channel_id = f.channel_id
     AND gs.group_seq = f.group_seq
    ORDER BY ${ANNOUNCEMENT_ORDER_CLAUSES[order]}
  `;
  if (limit !== null) {
    params.push(limit);
    text += ` LIMIT $${params.length}`;
  }
  const rows = await sql.query(text, params);
  return rows as unknown as AnnouncementRow[];
}

async function queryRankingRows(
  sql: Sql,
  guildId: string,
  range: DateRange,
  limit: number | null,
): Promise<Row[]> {
  const params: unknown[] = [
    guildId,
    range.endDate,
    effectiveStartDate(range),
  ];
  const conditions = [
    "m.guild_id = $1",
    "m.posted_at < (($2::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
    "m.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
  ];
  let text = `
    SELECT
      m.user_id AS user_id,
      COALESCE(u.display_name, m.user_id::text) AS display_name,
      u.avatar_url AS avatar_url,
      COUNT(*) AS message_count,
      COUNT(
        DISTINCT (m.posted_at AT TIME ZONE 'Asia/Tokyo')::date
      ) AS active_days
    FROM messages AS m
    LEFT JOIN users AS u ON u.user_id = m.user_id
    WHERE ${conditions.join(" AND ")}
    GROUP BY m.user_id, u.display_name, u.avatar_url
    ORDER BY message_count DESC, m.user_id ASC
  `;
  if (limit !== null) {
    params.push(limit);
    text += ` LIMIT $${params.length}`;
  }
  const rows = await sql.query(text, params);
  return rows as unknown as Row[];
}

async function loadOverview(
  sql: Sql,
  now: () => Date,
  guildId: string,
  range: DateRange,
  current?: Date,
): Promise<OverviewData> {
  const [
    summary,
    topDayRow,
    activityRows,
    hourlyRows,
    announcementRows,
    rankingRows,
  ] = await Promise.all([
    queryMessageSummary(sql, guildId, range),
    queryTopDay(sql, guildId, range),
    queryActivityRows(sql, guildId, range),
    queryActivityHourly(sql, guildId, range),
    queryAnnouncementRows(sql, range, "newest", null, "announcement", null),
    queryRankingRows(sql, guildId, range, OVERVIEW_RANKING_LIMIT),
  ]);

  const announcements = announcementRows.map((row) =>
    toAnnouncementItem(row, guildId),
  );
  const daily = buildDailyPoints(mapActivityRows(activityRows), range);
  const heatmap = buildActivityHeatmap(
    hourlyRows.map((row) => ({
      weekday: Number(row.weekday),
      bucket: Number(row.bucket),
      count: Number(row.message_count),
    })),
    daily.map((point) => point.date),
  );
  const topDay =
    topDayRow === null
      ? null
      : {
          date: String(topDayRow.day),
          messageCount: Number(topDayRow.message_count),
        };
  const messageCount = Number(summary.message_count ?? 0);

  return {
    range,
    messageCount,
    activeUsers: Number(summary.active_users ?? 0),
    averageMessagesPerDay:
      daily.length > 0 ? messageCount / daily.length : null,
    topDay,
    announcementCount: announcements.length,
    daily,
    ranking: rankingRows.map(toRankingItem),
    heatmap,
    bestSlot: bestPostingSlot(heatmap),
    latestAnnouncements: announcements.slice(0, LATEST_ANNOUNCEMENTS_LIMIT),
  };
}

async function loadAnnouncements(
  sql: Sql,
  guildId: string,
  range: DateRange,
  sort: "newest" | "reactions",
  language: AnnouncementLanguage,
): Promise<AnnouncementsData> {
  const rows = await queryAnnouncementRows(
    sql,
    range,
    sort,
    ANNOUNCEMENTS_PAGE_LIMIT,
    "announcement",
    language,
  );
  return {
    range,
    sort,
    language,
    announcements: rows.map((row) => toAnnouncementItem(row, guildId)),
  };
}

async function loadEvents(
  sql: Sql,
  guildId: string,
  range: DateRange,
  sort: "newest" | "reactions",
  language: AnnouncementLanguage,
): Promise<EventsData> {
  const rows = await queryAnnouncementRows(
    sql,
    range,
    sort,
    ANNOUNCEMENTS_PAGE_LIMIT,
    "event",
    language,
  );
  return {
    range,
    sort,
    language,
    events: rows.map((row) => toAnnouncementItem(row, guildId)),
  };
}

async function loadRanking(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<RankingData> {
  const rows = await queryRankingRows(sql, guildId, range, null);
  return {
    range,
    ranking: rows.map(toRankingItem),
  };
}

async function loadDaily(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<DailyData> {
  const [activityRows, announcementRows] = await Promise.all([
    queryActivityRows(sql, guildId, range),
    queryAnnouncementRows(sql, range, "oldest", null, "announcement", null),
  ]);
  const announcements = announcementRows.map((row) =>
    toAnnouncementItem(row, guildId),
  );
  const days = buildDailyPoints(mapActivityRows(activityRows), range);
  const announcementsByDate: DailyData["announcementsByDate"] = {};
  for (const announcement of announcements) {
    const date = jstDateTime(announcement.postedAt).date;
    const items =
      announcementsByDate[date] ??
      (announcementsByDate[date] = []);
    items.push({
      messageId: announcement.messageId,
      excerpt: announcement.excerpt,
      reactionCount: announcement.reactionCount,
      uniqueReactors: announcement.uniqueReactors,
    });
  }
  return { range, days, announcementsByDate };
}

/**
 * Create the read-only web data source backed by a Neon serverless client.
 * The client is created by the caller so this module never reads config or
 * connection strings.
 */
export function createNeonDataSource(
  sql: Sql,
  now: () => Date = () => new Date(),
): DataSource {
  return {
    overview: (guildId, range, current) =>
      loadOverview(sql, now, guildId, range, current),
    announcements: (guildId, range, sort, language) =>
      loadAnnouncements(sql, guildId, range, sort, language),
    events: (guildId, range, sort, language) =>
      loadEvents(sql, guildId, range, sort, language),
    ranking: (guildId, range) => loadRanking(sql, guildId, range),
    daily: (guildId, range) => loadDaily(sql, guildId, range),
  };
}
