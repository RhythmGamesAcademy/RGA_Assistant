import type { NeonQueryFunction } from "@neondatabase/serverless";

import type {
  AnnouncementLanguageFilter,
  DateRange,
  HeatmapCell,
} from "./analytics.js";

export type Sql = NeonQueryFunction<false, false>;

export interface DailyPoint {
  date: string;
  messageCount: number;
  activeUsers: number;
  announcementReactionCount: number;
}

export interface AnnouncementItem {
  messageId: string;
  channelId: string;
  postedAt: string;
  authorName: string;
  excerpt: string;
  reactionCount: number;
  uniqueReactors: number;
  reactions: { emoji: string; count: number }[];
  url: string;
}

export interface RegularItem {
  userId: string;
  displayName: string;
  activeDays: number;
  messageCount: number;
  averageIntervalDays: number | null;
}

export interface OverviewData {
  range: DateRange;
  messageCount: number;
  activeUsers: number;
  topDay: { date: string; messageCount: number } | null;
  announcementCount: number;
  averageReactionCount: number | null;
  daily: DailyPoint[];
  regularCount: number;
  regulars: RegularItem[];
  heatmap: HeatmapCell[][];
  bestSlot: HeatmapCell | null;
  latestAnnouncements: AnnouncementItem[];
}

export interface AnnouncementsData {
  range: DateRange;
  sort: "newest" | "reactions";
  language: AnnouncementLanguageFilter;
  announcements: AnnouncementItem[];
}

export interface RegularsData {
  regularCount: number;
  regulars: RegularItem[];
}

export interface DailyData {
  range: DateRange;
  days: DailyPoint[];
  announcementsByDate: Record<
    string,
    { messageId: string; excerpt: string; reactionCount: number }[]
  >;
}

export interface DataSource {
  overview(
    guildId: string,
    range: DateRange,
    now?: Date,
  ): Promise<OverviewData>;
  announcements(
    guildId: string,
    range: DateRange,
    sort: "newest" | "reactions",
    language: AnnouncementLanguageFilter,
  ): Promise<AnnouncementsData>;
  regulars(guildId: string, now: Date): Promise<RegularsData>;
  daily(guildId: string, range: DateRange): Promise<DailyData>;
}
