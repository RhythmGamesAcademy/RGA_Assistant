import type { NeonQueryFunction } from "@neondatabase/serverless";

import type {
  AnnouncementLanguage,
  DateRange,
  HeatmapCell,
} from "./analytics.js";

export type Sql = NeonQueryFunction<false, false>;

export interface DailyPoint {
  date: string;
  messageCount: number;
  activeUsers: number;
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

export interface RankingItem {
  userId: string;
  displayName: string;
  avatarUrl: string | null;
  messageCount: number;
  activeDays: number;
}

export interface OverviewData {
  range: DateRange;
  messageCount: number;
  activeUsers: number;
  averageMessagesPerDay: number | null;
  topDay: { date: string; messageCount: number } | null;
  announcementCount: number;
  daily: DailyPoint[];
  ranking: RankingItem[];
  heatmap: HeatmapCell[][];
  bestSlot: HeatmapCell | null;
  latestAnnouncements: AnnouncementItem[];
}

export interface AnnouncementsData {
  range: DateRange;
  sort: "newest" | "reactions";
  language: AnnouncementLanguage;
  announcements: AnnouncementItem[];
}

export interface EventsData {
  range: DateRange;
  sort: "newest" | "reactions";
  language: AnnouncementLanguage;
  events: AnnouncementItem[];
}

export interface RankingData {
  range: DateRange;
  ranking: RankingItem[];
}

export interface DailyData {
  range: DateRange;
  days: DailyPoint[];
  announcementsByDate: Record<
    string,
    {
      messageId: string;
      excerpt: string;
      reactionCount: number;
      uniqueReactors: number;
    }[]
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
    language: AnnouncementLanguage,
  ): Promise<AnnouncementsData>;
  events(
    guildId: string,
    range: DateRange,
    sort: "newest" | "reactions",
    language: AnnouncementLanguage,
  ): Promise<EventsData>;
  ranking(guildId: string, range: DateRange): Promise<RankingData>;
  daily(guildId: string, range: DateRange): Promise<DailyData>;
}
