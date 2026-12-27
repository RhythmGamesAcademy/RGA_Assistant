export type PeriodKey = "7" | "30" | "90" | "all";

export type AnnouncementLanguage = "ja" | "en";

export interface DateRange {
  key: PeriodKey;
  startDate: string | null;
  endDate: string;
}

export interface HeatmapCell {
  weekday: number;
  bucket: number;
  average: number | null;
  count: number;
}

/** Activity analytics aggregation starts at 2026-08-12 00:00 JST. */
export const ANALYTICS_START_DATE = "2026-08-12";

const PERIOD_KEYS: readonly PeriodKey[] = ["7", "30", "90", "all"];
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

/**
 * Resolve a period into a JST date range. The end date is JST today and the
 * start date is `days - 1` days earlier; `all` starts at the analytics
 * aggregation start date. Every period is clamped to that start date.
 */
export function resolveRange(key: PeriodKey, now: Date): DateRange {
  const endDate = jstDateString(now);
  if (key === "all") {
    return { key, startDate: ANALYTICS_START_DATE, endDate };
  }
  const [year, month, day] = endDate.split("-").map(Number);
  const start = new Date(Date.UTC(year, month - 1, day - (Number(key) - 1)));
  const startDate = formatDateParts(
    start.getUTCFullYear(),
    start.getUTCMonth() + 1,
    start.getUTCDate(),
  );
  return {
    key,
    startDate:
      startDate < ANALYTICS_START_DATE ? ANALYTICS_START_DATE : startDate,
    endDate,
  };
}

/** Parse a language query value, defaulting to Japanese. */
export function parseLanguage(
  value: string | undefined,
): AnnouncementLanguage {
  return value === "en" ? "en" : "ja";
}

/** Weekday index of a JST date string (YYYY-MM-DD): Monday=0 .. Sunday=6. */
export function weekdayIndex(date: string): number {
  const [year, month, day] = date.split("-").map(Number);
  return (new Date(Date.UTC(year, month - 1, day)).getUTCDay() + 6) % 7;
}

export interface ActivityBucketCount {
  weekday: number;
  bucket: number;
  count: number;
}

/**
 * Aggregate message counts into 7 weekday rows (Monday=0) by 8 three-hour JST
 * buckets. Each cell's average is messages per occurrence of that weekday in
 * the supplied JST dates; cells for weekdays absent from the dates are null.
 */
export function buildActivityHeatmap(
  counts: readonly ActivityBucketCount[],
  dates: readonly string[],
): HeatmapCell[][] {
  const sums = Array.from({ length: HEATMAP_WEEKDAYS }, () =>
    new Array<number>(HEATMAP_BUCKETS).fill(0),
  );
  const dayCounts = new Array<number>(HEATMAP_WEEKDAYS).fill(0);

  for (const date of dates) {
    dayCounts[weekdayIndex(date)] += 1;
  }
  for (const entry of counts) {
    if (
      !Number.isInteger(entry.weekday) ||
      entry.weekday < 0 ||
      entry.weekday >= HEATMAP_WEEKDAYS ||
      !Number.isInteger(entry.bucket) ||
      entry.bucket < 0 ||
      entry.bucket >= HEATMAP_BUCKETS ||
      !Number.isFinite(entry.count)
    ) {
      continue;
    }
    sums[entry.weekday][entry.bucket] += entry.count;
  }

  return sums.map((row, weekday) =>
    row.map((sum, bucket) => {
      const count = dayCounts[weekday];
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
