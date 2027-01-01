export type PeriodKey = "7" | "30" | "90" | "all";

export type AnnouncementLanguage = "ja" | "en" | "other";

export type AnnouncementLanguageFilter = "all" | "ja" | "en";

export const JAPANESE_ANNOUNCEMENT_CHANNEL_ID = "1518532515353333862";
export const ENGLISH_ANNOUNCEMENT_CHANNEL_ID = "1551601251626651649";

export interface DateRange {
  key: PeriodKey;
  startDate: string | null;
  endDate: string;
}

export interface HeatmapCell {
  weekday: number;
  bucket: number;
  count: number;
}

const PERIOD_KEYS: readonly PeriodKey[] = ["7", "30", "90", "all"];
const ANNOUNCEMENT_LANGUAGE_FILTERS: readonly AnnouncementLanguageFilter[] = [
  "all",
  "ja",
  "en",
];
const ANNOUNCEMENT_LANGUAGE_BY_CHANNEL: Readonly<
  Record<string, AnnouncementLanguage>
> = {
  [JAPANESE_ANNOUNCEMENT_CHANNEL_ID]: "ja",
  [ENGLISH_ANNOUNCEMENT_CHANNEL_ID]: "en",
};
const HEATMAP_WEEKDAYS = 7;
const HEATMAP_BUCKETS = 8;
const JST_TIME_ZONE = "Asia/Tokyo";

const jstFormatter = new Intl.DateTimeFormat("en-US", {
  timeZone: JST_TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const numberFormatter = new Intl.NumberFormat("en-US");

interface JstDateTimeParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

function jstParts(date: Date): JstDateTimeParts {
  const parts: Partial<Record<Intl.DateTimeFormatPartTypes, string>> = {};
  for (const part of jstFormatter.formatToParts(date)) {
    parts[part.type] = part.value;
  }
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
  };
}

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function formatDateParts(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

/** Return the JST calendar date (YYYY-MM-DD) of an instant. */
export function jstDateString(now: Date): string {
  const parts = jstParts(now);
  return formatDateParts(parts.year, parts.month, parts.day);
}

/**
 * Convert an ISO instant into JST calendar/clock fields.
 * weekday is 0 (Monday) through 6 (Sunday); label is `YYYY/MM/DD HH:MM`.
 */
export function jstDateTime(iso: string): {
  date: string;
  weekday: number;
  hour: number;
  label: string;
} {
  const instant = new Date(iso);
  const parts = jstParts(instant);
  const date = formatDateParts(parts.year, parts.month, parts.day);
  const utcDay = new Date(
    Date.UTC(parts.year, parts.month - 1, parts.day),
  ).getUTCDay();
  const weekday = (utcDay + 6) % 7;
  return {
    date,
    weekday,
    hour: parts.hour,
    label:
      `${parts.year}/${pad2(parts.month)}/${pad2(parts.day)} ` +
      `${pad2(parts.hour)}:${pad2(parts.minute)}`,
  };
}

/** Parse a period query value, falling back when it is not a valid PeriodKey. */
export function parsePeriod(
  value: string | undefined,
  fallback: PeriodKey,
): PeriodKey {
  return PERIOD_KEYS.includes(value as PeriodKey)
    ? (value as PeriodKey)
    : fallback;
}

/** Parse a language filter query value, falling back to "all". */
export function parseAnnouncementLanguage(
  value: string | undefined,
): AnnouncementLanguageFilter {
  return ANNOUNCEMENT_LANGUAGE_FILTERS.includes(
    value as AnnouncementLanguageFilter,
  )
    ? (value as AnnouncementLanguageFilter)
    : "all";
}

/**
 * Classify an announcement by its posting channel. Only the two configured
 * announcement channels are classified; any other channel is "other".
 */
export function announcementLanguageForChannel(
  channelId: string,
): AnnouncementLanguage {
  return ANNOUNCEMENT_LANGUAGE_BY_CHANNEL[channelId] ?? "other";
}

/**
 * Resolve a period into a JST date range. The end date is JST today and the
 * start date is `days - 1` days earlier; `all` has no start date.
 */
export function resolveRange(key: PeriodKey, now: Date): DateRange {
  const endDate = jstDateString(now);
  if (key === "all") {
    return { key, startDate: null, endDate };
  }
  const [year, month, day] = endDate.split("-").map(Number);
  const start = new Date(Date.UTC(year, month - 1, day - (Number(key) - 1)));
  return {
    key,
    startDate: formatDateParts(
      start.getUTCFullYear(),
      start.getUTCMonth() + 1,
      start.getUTCDate(),
    ),
    endDate,
  };
}

/** Return 30 / activeDays rounded to one decimal, or null for non-positive input. */
export function averageIntervalDays(activeDays: number): number | null {
  if (!Number.isFinite(activeDays) || activeDays <= 0) {
    return null;
  }
  return Math.round((30 / activeDays) * 10) / 10;
}

/**
 * Aggregate announcement reaction averages into 7 weekday rows (Monday=0)
 * by 8 three-hour JST buckets (0-3 ... 21-24). Empty cells have average null.
 */
export function buildHeatmap(
  announcements: { postedAt: string; reactionCount: number }[],
): HeatmapCell[][] {
  const sums = Array.from({ length: HEATMAP_WEEKDAYS }, () =>
    new Array<number>(HEATMAP_BUCKETS).fill(0),
  );
  const counts = Array.from({ length: HEATMAP_WEEKDAYS }, () =>
    new Array<number>(HEATMAP_BUCKETS).fill(0),
  );

  for (const announcement of announcements) {
    const { weekday, hour } = jstDateTime(announcement.postedAt);
    const bucket = Math.floor(hour / HOURS_PER_BUCKET);
    sums[weekday][bucket] += announcement.reactionCount;
    counts[weekday][bucket] += 1;
  }

  return sums.map((row, weekday) =>
    row.map((sum, bucket) => {
      const count = counts[weekday][bucket];
      return {
        weekday,
        bucket,
        average: count > 0 ? sum / count : null,
        count,
      };
    }),
  );
}

/**
 * Pick the cell with the highest average among cells with count > 0.
 * Ties are broken by weekday, then bucket, ascending.
 */
export function bestPostingSlot(heatmap: HeatmapCell[][]): HeatmapCell | null {
  let best: HeatmapCell | null = null;
  for (const row of heatmap) {
    for (const cell of row) {
      if (cell.count <= 0 || cell.average === null) {
        continue;
      }
      if (
        best === null ||
        best.average === null ||
        cell.average > best.average ||
        (cell.average === best.average &&
          (cell.weekday < best.weekday ||
            (cell.weekday === best.weekday && cell.bucket < best.bucket)))
      ) {
        best = cell;
      }
    }
  }
  return best;
}

/** Format a number with thousands separators (e.g. 1234567 -> 1,234,567). */
export function formatNumber(value: number): string {
  return numberFormatter.format(value);
}
