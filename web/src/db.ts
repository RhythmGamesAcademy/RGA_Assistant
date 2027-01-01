import {
  announcementLanguageForChannel,
  averageIntervalDays,
  bestPostingSlot,
  buildHeatmap,
  jstDateTime,
  jstDateString,
} from "./analytics.js";
import type {
  AnnouncementLanguageFilter,
  DateRange,
} from "./analytics.js";
import type {
  AnnouncementItem,
  AnnouncementsData,
  DailyData,
  DailyPoint,
  DataSource,
  OverviewData,
  RegularItem,
  RegularsData,
  Sql,
} from "./types.js";

const REGULAR_WINDOW_DAYS = 30;
const REGULAR_MIN_ACTIVE_DAYS = 10;
const ANNOUNCEMENTS_PAGE_LIMIT = 100;
const LATEST_ANNOUNCEMENTS_LIMIT = 5;
const OVERVIEW_REGULARS_LIMIT = 10;

type Row = Record<string, unknown>;

function pad2(value: number): string {
  return String(value).padStart(2, "0");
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

/** Average reaction count rounded to one decimal, or null with no announcements. */
export function computeAverageReactionCount(
  reactionCounts: readonly number[],
): number | null {
  if (reactionCounts.length === 0) {
    return null;
  }
  const total = reactionCounts.reduce((sum, count) => sum + count, 0);
  return Math.round((total / reactionCounts.length) * 10) / 10;
}

export interface DailyPointInput {
  date: string;
  messageCount: number;
  activeUsers: number;
  announcementReactionCount?: number;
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
      announcementReactionCount: row.announcementReactionCount ?? 0,
    });
  }

  let startDate = range.startDate;
  if (startDate === null) {
    const dates = [...byDate.keys()].sort();
    if (dates.length === 0) {
      return [];
    }
    startDate = dates[0];
  }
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
        announcementReactionCount: 0,
      },
    );
    cursor = addDays(cursor, 1);
  }
  return points;
}

interface DayActivity {
  date: string;
  messageCount: number;
  activeUsers: number;
}

function mapActivityRows(rows: readonly Row[]): DayActivity[] {
  return rows.map((row) => ({
    date: String(row.date),
    messageCount: Number(row.message_count),
    activeUsers: Number(row.active_users),
  }));
}

interface DailyActivitySource {
  postedAt: string;
  reactionCount: number;
}

function buildDailyInputs(
  activity: readonly DayActivity[],
  announcements: readonly DailyActivitySource[],
): DailyPointInput[] {
  const reactionByDate = new Map<string, number>();
  for (const announcement of announcements) {
    const date = jstDateTime(announcement.postedAt).date;
    reactionByDate.set(
      date,
      (reactionByDate.get(date) ?? 0) + announcement.reactionCount,
    );
  }

  const byDate = new Map<string, DailyPointInput>();
  for (const day of activity) {
    byDate.set(day.date, {
      date: day.date,
      messageCount: day.messageCount,
      activeUsers: day.activeUsers,
      announcementReactionCount: 0,
    });
  }
  for (const [date, reactionCount] of reactionByDate) {
    const existing = byDate.get(date);
    if (existing) {
      existing.announcementReactionCount = reactionCount;
    } else {
      byDate.set(date, {
        date,
        messageCount: 0,
        activeUsers: 0,
        announcementReactionCount: reactionCount,
      });
    }
  }
  return [...byDate.values()];
}

function toRegularItem(row: Row): RegularItem {
  const userId = String(row.user_id);
  const activeDays = Number(row.active_days);
  const displayName =
    row.display_name === null || row.display_name === undefined
      ? userId
      : String(row.display_name);
  return {
    userId,
    displayName,
    activeDays,
    messageCount: Number(row.message_count),
    averageIntervalDays: averageIntervalDays(activeDays),
  };
}

async function queryMessageSummary(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row> {
  const startDate = range.startDate;
  const endDate = range.endDate;
  const rows =
    startDate === null
      ? await sql`
          SELECT
            COUNT(*) AS message_count,
            COUNT(DISTINCT user_id) AS active_users
          FROM messages
          WHERE guild_id = ${guildId}
            AND posted_at < (
              (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
            )
        `
      : await sql`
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
  const startDate = range.startDate;
  const endDate = range.endDate;
  const rows =
    startDate === null
      ? await sql`
          SELECT
            to_char(
              (posted_at AT TIME ZONE 'Asia/Tokyo')::date,
              'YYYY-MM-DD'
            ) AS day,
            COUNT(*) AS message_count
          FROM messages
          WHERE guild_id = ${guildId}
            AND posted_at < (
              (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
            )
          GROUP BY 1
          ORDER BY message_count DESC, day ASC
          LIMIT 1
        `
      : await sql`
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
  const startDate = range.startDate;
  const endDate = range.endDate;
  if (startDate === null) {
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
        AND posted_at < (
          (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
        )
      GROUP BY 1
      ORDER BY 1
    `;
  }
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

async function queryMessageHeatmap(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<Row[]> {
  const startDate = range.startDate;
  const endDate = range.endDate;
  if (startDate === null) {
    return await sql`
      SELECT
        EXTRACT(ISODOW FROM posted_at AT TIME ZONE 'Asia/Tokyo')::int - 1
          AS weekday,
        FLOOR(
          EXTRACT(HOUR FROM posted_at AT TIME ZONE 'Asia/Tokyo') / 3
        )::int AS bucket,
        COUNT(*) AS message_count
      FROM messages
      WHERE guild_id = ${guildId}
        AND posted_at < (
          (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
        )
      GROUP BY 1, 2
      ORDER BY 1, 2
    `;
  }
  return await sql`
    SELECT
      EXTRACT(ISODOW FROM posted_at AT TIME ZONE 'Asia/Tokyo')::int - 1
        AS weekday,
      FLOOR(
        EXTRACT(HOUR FROM posted_at AT TIME ZONE 'Asia/Tokyo') / 3
      )::int AS bucket,
      COUNT(*) AS message_count
    FROM messages
    WHERE guild_id = ${guildId}
      AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND posted_at < (
        (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
    GROUP BY 1, 2
    ORDER BY 1, 2
  `;
}

const ANNOUNCEMENT_ORDER_CLAUSES = {
  newest: "a.posted_at DESC, a.message_id DESC",
  reactions: "reaction_count DESC, a.posted_at DESC, a.message_id DESC",
  oldest: "a.posted_at ASC, a.message_id ASC",
} as const;

type AnnouncementOrder = keyof typeof ANNOUNCEMENT_ORDER_CLAUSES;

async function queryAnnouncementRows(
  sql: Sql,
  range: DateRange,
  order: AnnouncementOrder,
  limit: number | null,
): Promise<AnnouncementRow[]> {
  const conditions = [
    "a.deleted_at IS NULL",
    "a.posted_at < (($1::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
  ];
  const params: unknown[] = [range.endDate];
  if (range.startDate !== null) {
    params.push(range.startDate);
    conditions.push(
      `a.posted_at >= ($${params.length}::timestamp AT TIME ZONE 'Asia/Tokyo')`,
    );
  }

  let text = `
    SELECT
      a.message_id,
      a.channel_id,
      a.posted_at,
      a.author_name,
      a.excerpt,
      COUNT(r.user_id) AS reaction_count,
      COUNT(DISTINCT r.user_id) AS unique_reactors,
      COALESCE(
        (
          SELECT json_agg(x ORDER BY x.count DESC, x.emoji ASC)
          FROM (
            SELECT r2.emoji AS emoji, COUNT(*) AS count
            FROM announcement_reactions AS r2
            WHERE r2.message_id = a.message_id
            GROUP BY r2.emoji
          ) AS x
        ),
        '[]'::json
      ) AS reactions
    FROM announcements AS a
    LEFT JOIN announcement_reactions AS r
      ON r.message_id = a.message_id
    WHERE ${conditions.join(" AND ")}
    GROUP BY
      a.message_id, a.channel_id, a.posted_at,
      a.author_name, a.excerpt
    ORDER BY ${ANNOUNCEMENT_ORDER_CLAUSES[order]}
  `;
  if (limit !== null) {
    params.push(limit);
    text += ` LIMIT $${params.length}`;
  }
  const rows = await sql.query(text, params);
  return rows as unknown as AnnouncementRow[];
}

async function queryRegularsCount(
  sql: Sql,
  guildId: string,
  startDate: string,
  endDate: string,
): Promise<number> {
  const rows = await sql`
    SELECT COUNT(*) AS count
    FROM (
      SELECT user_id
      FROM messages
      WHERE guild_id = ${guildId}
        AND posted_at >= (${startDate}::timestamp AT TIME ZONE 'Asia/Tokyo')
        AND posted_at < (
          (${endDate}::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
        )
      GROUP BY user_id
      HAVING COUNT(
        DISTINCT (posted_at AT TIME ZONE 'Asia/Tokyo')::date
      ) >= 10
    ) AS regulars
  `;
  return Number(rows[0]?.count ?? 0);
}

async function queryRegularRows(
  sql: Sql,
  guildId: string,
  startDate: string,
  endDate: string,
  limit: number | null,
): Promise<Row[]> {
  const params: unknown[] = [guildId, startDate, endDate];
  let text = `
    SELECT
      m.user_id AS user_id,
      COALESCE(u.display_name, m.user_id::text) AS display_name,
      COUNT(
        DISTINCT (m.posted_at AT TIME ZONE 'Asia/Tokyo')::date
      ) AS active_days,
      COUNT(*) AS message_count
    FROM messages AS m
    LEFT JOIN users AS u ON u.user_id = m.user_id
    WHERE m.guild_id = $1
      AND m.posted_at >= ($2::timestamp AT TIME ZONE 'Asia/Tokyo')
      AND m.posted_at < (
        ($3::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo'
      )
    GROUP BY m.user_id, u.display_name
    HAVING COUNT(
      DISTINCT (m.posted_at AT TIME ZONE 'Asia/Tokyo')::date
    ) >= ${REGULAR_MIN_ACTIVE_DAYS}
    ORDER BY active_days DESC, message_count DESC, m.user_id ASC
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
  const today = jstDateString(current ?? now());
  const regularStart = addDays(today, -(REGULAR_WINDOW_DAYS - 1));

  const [
    summary,
    topDayRow,
    activityRows,
    heatmapRows,
    announcementRows,
    regularCount,
    regularRows,
  ] = await Promise.all([
    queryMessageSummary(sql, guildId, range),
    queryTopDay(sql, guildId, range),
    queryActivityRows(sql, guildId, range),
    queryMessageHeatmap(sql, guildId, range),
    queryAnnouncementRows(sql, range, "newest", null),
    queryRegularsCount(sql, guildId, regularStart, today),
    queryRegularRows(
      sql,
      guildId,
      regularStart,
      today,
      OVERVIEW_REGULARS_LIMIT,
    ),
  ]);

  const announcements = announcementRows.map((row) =>
    toAnnouncementItem(row, guildId),
  );
  const activity = mapActivityRows(activityRows);
  const daily = buildDailyPoints(
    buildDailyInputs(activity, announcements),
    range,
  );
  const heatmap = buildHeatmap(
    heatmapRows.map((row) => ({
      weekday: Number(row.weekday),
      bucket: Number(row.bucket),
      count: Number(row.message_count),
    })),
  );
  const topDay =
    topDayRow === null
      ? null
      : {
          date: String(topDayRow.day),
          messageCount: Number(topDayRow.message_count),
        };

  return {
    range,
    messageCount: Number(summary.message_count ?? 0),
    activeUsers: Number(summary.active_users ?? 0),
    topDay,
    announcementCount: announcements.length,
    averageReactionCount: computeAverageReactionCount(
      announcements.map((announcement) => announcement.reactionCount),
    ),
    daily,
    regularCount,
    regulars: regularRows
      .slice(0, OVERVIEW_REGULARS_LIMIT)
      .map(toRegularItem),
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
  language: AnnouncementLanguageFilter,
): Promise<AnnouncementsData> {
  const rows = await queryAnnouncementRows(
    sql,
    range,
    sort,
    language === "all" ? ANNOUNCEMENTS_PAGE_LIMIT : null,
  );
  const announcements = rows.map((row) =>
    toAnnouncementItem(row, guildId),
  );
  const filtered =
    language === "all"
      ? announcements
      : announcements.filter(
          (announcement) =>
            announcementLanguageForChannel(announcement.channelId) ===
            language,
        );
  return {
    range,
    sort,
    language,
    announcements: filtered.slice(0, ANNOUNCEMENTS_PAGE_LIMIT),
  };
}

async function loadRegulars(
  sql: Sql,
  guildId: string,
  now: Date,
): Promise<RegularsData> {
  const today = jstDateString(now);
  const startDate = addDays(today, -(REGULAR_WINDOW_DAYS - 1));
  const [regularCount, rows] = await Promise.all([
    queryRegularsCount(sql, guildId, startDate, today),
    queryRegularRows(sql, guildId, startDate, today, null),
  ]);
  return {
    regularCount,
    regulars: rows.map(toRegularItem),
  };
}

async function loadDaily(
  sql: Sql,
  guildId: string,
  range: DateRange,
): Promise<DailyData> {
  const [activityRows, announcementRows] = await Promise.all([
    queryActivityRows(sql, guildId, range),
    queryAnnouncementRows(sql, range, "oldest", null),
  ]);
  const announcements = announcementRows.map((row) =>
    toAnnouncementItem(row, guildId),
  );
  const days = buildDailyPoints(
    buildDailyInputs(mapActivityRows(activityRows), announcements),
    range,
  );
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
    regulars: (guildId, current) => loadRegulars(sql, guildId, current),
    daily: (guildId, range) => loadDaily(sql, guildId, range),
  };
}
