import { describe, expect, it } from "vitest";

import type { DateRange } from "./analytics";
import {
  buildDailyPoints,
  createNeonDataSource,
  toAnnouncementItem,
} from "./db";
import type { Sql } from "./types";

interface QueryCall {
  text: string;
  params: unknown[];
  via: "tag" | "query";
}

function normalizeSql(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/**
 * Build a fake Neon sql function that records tagged-template and
 * sql.query() calls. It never touches a real database.
 */
function createFakeSql(
  handler: (text: string, params: unknown[]) => unknown[],
): {
  sql: Sql;
  calls: QueryCall[];
} {
  const calls: QueryCall[] = [];
  const run = (
    text: string,
    params: unknown[],
    via: "tag" | "query",
  ): Promise<unknown[]> => {
    calls.push({ text, params, via });
    try {
      return Promise.resolve(handler(normalizeSql(text), params));
    } catch (error) {
      return Promise.reject(error);
    }
  };
  const tag = (strings: TemplateStringsArray, ...values: unknown[]) => {
    let text = strings[0];
    for (let index = 0; index < values.length; index += 1) {
      text += `$${index + 1}${strings[index + 1]}`;
    }
    return run(text, values, "tag");
  };
  const fake = Object.assign(tag, {
    query: (text: string, params: unknown[] = []) =>
      run(text, params, "query"),
  });
  return { sql: fake as unknown as Sql, calls };
}

const FIXED_RANGE: DateRange = {
  key: "7",
  startDate: "2026-12-20",
  endDate: "2026-12-26",
};

const ALL_RANGE: DateRange = {
  key: "all",
  startDate: null,
  endDate: "2026-12-26",
};

describe("buildDailyPoints", () => {
  it("固定期間は startDate〜endDate の欠損日を 0 で補完する", () => {
    const points = buildDailyPoints(
      [
        {
          date: "2026-12-22",
          messageCount: 10,
          activeUsers: 3,
        },
        {
          date: "2026-12-26",
          messageCount: 20,
          activeUsers: 4,
        },
      ],
      FIXED_RANGE,
    );

    expect(points.map((point) => point.date)).toEqual([
      "2026-12-20",
      "2026-12-21",
      "2026-12-22",
      "2026-12-23",
      "2026-12-24",
      "2026-12-25",
      "2026-12-26",
    ]);
    expect(points[0]).toEqual({
      date: "2026-12-20",
      messageCount: 0,
      activeUsers: 0,
    });
    expect(points[2]).toEqual({
      date: "2026-12-22",
      messageCount: 10,
      activeUsers: 3,
    });
    expect(points[6]).toEqual({
      date: "2026-12-26",
      messageCount: 20,
      activeUsers: 4,
    });
  });

  it("固定期間でデータが 0 件でも全日 0 で埋める", () => {
    const points = buildDailyPoints([], FIXED_RANGE);
    expect(points).toHaveLength(7);
    expect(points.every((point) => point.messageCount === 0)).toBe(true);
    expect(points[0].date).toBe("2026-12-20");
    expect(points[6].date).toBe("2026-12-26");
  });

  it("all は 2026-08-12 から endDate までを補完する", () => {
    const points = buildDailyPoints(
      [
        {
          date: "2026-12-24",
          messageCount: 5,
          activeUsers: 2,
        },
        {
          date: "2026-12-26",
          messageCount: 7,
          activeUsers: 3,
        },
      ],
      ALL_RANGE,
    );

    expect(points).toHaveLength(137);
    expect(points[0]).toEqual({
      date: "2026-08-12",
      messageCount: 0,
      activeUsers: 0,
    });
    expect(points.find((point) => point.date === "2026-12-24")).toEqual({
      date: "2026-12-24",
      messageCount: 5,
      activeUsers: 2,
    });
    expect(points.find((point) => point.date === "2026-12-25")).toEqual({
      date: "2026-12-25",
      messageCount: 0,
      activeUsers: 0,
    });
    expect(points.at(-1)).toEqual({
      date: "2026-12-26",
      messageCount: 7,
      activeUsers: 3,
    });
  });

  it("all でデータが 0 件でも 2026-08-12 から全日 0 で埋める", () => {
    const points = buildDailyPoints([], ALL_RANGE);
    expect(points).toHaveLength(137);
    expect(points[0].date).toBe("2026-08-12");
    expect(points.at(-1)?.date).toBe("2026-12-26");
    expect(points.every((point) => point.messageCount === 0)).toBe(true);
  });

  it("年をまたぐ固定期間も JST 日付で連続して補完する", () => {
    const points = buildDailyPoints([], {
      key: "7",
      startDate: "2026-12-29",
      endDate: "2027-01-01",
    });
    expect(points.map((point) => point.date)).toEqual([
      "2026-12-29",
      "2026-12-30",
      "2026-12-31",
      "2027-01-01",
    ]);
  });
});

describe("toAnnouncementItem", () => {
  it("行の BIGINT 文字列・件数・リアクション内訳・Discord URL を変換する", () => {
    const item = toAnnouncementItem(
      {
        message_id: "9007199254740993",
        channel_id: 555,
        posted_at: "2026-12-25T15:00:00.000Z",
        author_name: "運営",
        excerpt: "告知本文",
        reaction_count: "3",
        unique_reactors: "2",
        reactions: [
          { emoji: "👍", count: 2 },
          { emoji: "🔥", count: 1 },
        ],
      },
      "111",
    );

    expect(item).toEqual({
      messageId: "9007199254740993",
      channelId: "555",
      postedAt: "2026-12-25T15:00:00.000Z",
      authorName: "運営",
      excerpt: "告知本文",
      reactionCount: 3,
      uniqueReactors: 2,
      reactions: [
        { emoji: "👍", count: 2 },
        { emoji: "🔥", count: 1 },
      ],
      url: "https://discord.com/channels/111/555/9007199254740993",
    });
  });

  it("Date の投稿日時を ISO 文字列にし、reactions が JSON 文字列でも解釈する", () => {
    const item = toAnnouncementItem(
      {
        message_id: 10,
        channel_id: "20",
        posted_at: new Date("2026-12-25T15:00:00.000Z"),
        author_name: "運営",
        excerpt: "本文",
        reaction_count: 2,
        unique_reactors: 1,
        reactions: JSON.stringify([
          { emoji: "🔥", count: 1 },
          { emoji: "👍", count: 2 },
        ]),
      },
      "111",
    );

    expect(item.postedAt).toBe("2026-12-25T15:00:00.000Z");
    expect(item.reactions).toEqual([
      { emoji: "👍", count: 2 },
      { emoji: "🔥", count: 1 },
    ]);
  });

  it("reactions が欠けていても空配列にする", () => {
    const item = toAnnouncementItem(
      {
        message_id: "1",
        channel_id: "2",
        posted_at: "2026-12-25T00:00:00Z",
        author_name: "運営",
        excerpt: "本文",
        reaction_count: "0",
        unique_reactors: "0",
      },
      "111",
    );
    expect(item.reactions).toEqual([]);
    expect(item.reactionCount).toBe(0);
  });
});

describe("createNeonDataSource.overview", () => {
  const announcementRows = [
    {
      message_id: "101",
      channel_id: "900",
      posted_at: "2026-12-26T01:00:00.000Z",
      author_name: "運営A",
      excerpt: "告知1",
      reaction_count: "5",
      unique_reactors: "4",
      reactions: [
        { emoji: "👍", count: 3 },
        { emoji: "🔥", count: 2 },
      ],
    },
    {
      message_id: "102",
      channel_id: "900",
      posted_at: "2026-12-25T15:30:00.000Z",
      author_name: "運営A",
      excerpt: "告知2",
      reaction_count: "3",
      unique_reactors: "2",
      reactions: [{ emoji: "👍", count: 3 }],
    },
    {
      message_id: "103",
      channel_id: "900",
      posted_at: "2026-12-24T15:00:00.000Z",
      author_name: "運営B",
      excerpt: "告知3",
      reaction_count: "1",
      unique_reactors: "1",
      reactions: [{ emoji: "👀", count: 1 }],
    },
    {
      message_id: "104",
      channel_id: "900",
      posted_at: "2026-12-24T14:59:00.000Z",
      author_name: "運営B",
      excerpt: "告知4",
      reaction_count: "2",
      unique_reactors: "2",
      reactions: [{ emoji: "👍", count: 2 }],
    },
    {
      message_id: "105",
      channel_id: "900",
      posted_at: "2026-12-22T03:00:00.000Z",
      author_name: "運営C",
      excerpt: "告知5",
      reaction_count: "4",
      unique_reactors: "3",
      reactions: [{ emoji: "🎉", count: 4 }],
    },
    {
      message_id: "106",
      channel_id: "900",
      posted_at: "2026-12-20T00:00:00.000Z",
      author_name: "運営C",
      excerpt: "告知6",
      reaction_count: "0",
      unique_reactors: "0",
      reactions: [],
    },
  ];

  const rankingRows = [
    {
      user_id: "301",
      display_name: "太郎",
      avatar_url: "https://cdn.discordapp.com/avatars/301/a.png?size=128",
      active_days: "5",
      message_count: "20",
    },
    {
      user_id: "302",
      display_name: "花子",
      avatar_url: null,
      active_days: "3",
      message_count: "10",
    },
  ];

  const activityRows = [
    { date: "2026-12-22", message_count: "10", active_users: "3" },
    { date: "2026-12-26", message_count: "20", active_users: "4" },
  ];

  const hourlyRows = [
    { weekday: "0", bucket: "0", message_count: "10" },
    { weekday: "5", bucket: "7", message_count: "20" },
  ];

  it("概要の集計結果・日別・活動量ヒートマップ・ランキング・直近告知を組み立てる", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) return announcementRows;
      if (text.includes("ISODOW")) return hourlyRows;
      if (text.includes("LEFT JOIN users")) return rankingRows;
      if (text.includes("ORDER BY message_count DESC, day ASC")) {
        return [{ day: "2026-12-24", message_count: "12" }];
      }
      if (text.includes("AS date")) return activityRows;
      if (text.includes("FROM messages")) {
        return [{ message_count: "30", active_users: "4" }];
      }
      throw new Error(`unexpected query: ${text}`);
    });

    const source = createNeonDataSource(
      sql,
      () => new Date("2026-12-25T15:00:00Z"),
    );
    const data = await source.overview("111", FIXED_RANGE);

    expect(data.range).toEqual(FIXED_RANGE);
    expect(data.messageCount).toBe(30);
    expect(data.activeUsers).toBe(4);
    expect(data.averageMessagesPerDay).toBeCloseTo(30 / 7);
    expect(data.topDay).toEqual({ date: "2026-12-24", messageCount: 12 });
    expect(data.announcementCount).toBe(6);
    expect(data.ranking).toEqual([
      {
        userId: "301",
        displayName: "太郎",
        avatarUrl: "https://cdn.discordapp.com/avatars/301/a.png?size=128",
        activeDays: 5,
        messageCount: 20,
      },
      {
        userId: "302",
        displayName: "花子",
        avatarUrl: null,
        activeDays: 3,
        messageCount: 10,
      },
    ]);
    expect(data.daily.map((point) => point.date)).toEqual([
      "2026-12-20",
      "2026-12-21",
      "2026-12-22",
      "2026-12-23",
      "2026-12-24",
      "2026-12-25",
      "2026-12-26",
    ]);
    expect(data.daily.find((point) => point.date === "2026-12-26")).toEqual({
      date: "2026-12-26",
      messageCount: 20,
      activeUsers: 4,
    });
    expect(data.daily.find((point) => point.date === "2026-12-25")).toEqual({
      date: "2026-12-25",
      messageCount: 0,
      activeUsers: 0,
    });

    // 2026-12-20..26 は各曜日が1回ずつ出現する
    expect(data.heatmap).toHaveLength(7);
    expect(data.heatmap.every((row) => row.length === 8)).toBe(true);
    expect(data.heatmap[0][0]).toEqual({
      weekday: 0,
      bucket: 0,
      average: 10,
      count: 1,
    });
    expect(data.heatmap[5][7]).toEqual({
      weekday: 5,
      bucket: 7,
      average: 20,
      count: 1,
    });
    expect(data.bestSlot).toBe(data.heatmap[5][7]);

    expect(data.latestAnnouncements).toHaveLength(5);
    expect(data.latestAnnouncements.map((item) => item.messageId)).toEqual([
      "101",
      "102",
      "103",
      "104",
      "105",
    ]);
    expect(data.latestAnnouncements[0].url).toBe(
      "https://discord.com/channels/111/900/101",
    );

    const messageCalls = calls.filter((call) => {
      const normalized = normalizeSql(call.text);
      return normalized.includes("FROM messages");
    });
    // summary, top day, activity rows, hourly rows, ranking rows
    expect(messageCalls).toHaveLength(5);
    const announcementCall = calls.find((call) =>
      normalizeSql(call.text).includes("FROM announcements"),
    );
    expect(announcementCall?.params).toEqual([
      "2026-12-26",
      "announcement",
      "2026-12-20",
    ]);
    const normalizedAnnouncement = normalizeSql(announcementCall?.text ?? "");
    expect(normalizedAnnouncement).toContain("WITH tracked AS");
    expect(normalizedAnnouncement).toContain("a.deleted_at IS NULL");
    expect(normalizedAnnouncement).toContain("a.kind = $2");
    expect(normalizedAnnouncement).toContain("INTERVAL '1 hour'");
    expect(normalizedAnnouncement).toContain(
      "r.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalizedAnnouncement).toContain(
      "r.posted_at < (($1::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalizedAnnouncement).not.toContain("a.language");

    const rankingCall = calls.find((call) =>
      normalizeSql(call.text).includes("LEFT JOIN users"),
    );
    expect(rankingCall?.params).toEqual([
      "111",
      "2026-12-26",
      "2026-12-20",
      10,
    ]);
    const hourlyCall = calls.find((call) =>
      normalizeSql(call.text).includes("ISODOW"),
    );
    expect(hourlyCall?.params).toEqual([
      "111",
      "2026-12-20",
      "2026-12-26",
    ]);
  });

  it("all も 2026-08-12 を下限にメッセージ集計する", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) return [];
      if (text.includes("ISODOW")) return [];
      if (text.includes("LEFT JOIN users")) return [];
      if (text.includes("ORDER BY message_count DESC, day ASC")) return [];
      if (text.includes("AS date")) return [];
      if (text.includes("FROM messages")) {
        return [{ message_count: "0", active_users: "0" }];
      }
      throw new Error(`unexpected query: ${text}`);
    });

    const source = createNeonDataSource(
      sql,
      () => new Date("2026-12-26T00:00:00Z"),
    );
    const data = await source.overview("111", ALL_RANGE);

    expect(data.daily).toHaveLength(137);
    expect(data.daily[0]).toEqual({
      date: "2026-08-12",
      messageCount: 0,
      activeUsers: 0,
    });
    expect(data.averageMessagesPerDay).toBe(0);
    expect(data.announcementCount).toBe(0);
    expect(data.topDay).toBeNull();
    expect(data.bestSlot?.average).toBe(0);

    const announcementsCall = calls.find((call) =>
      normalizeSql(call.text).includes("FROM announcements"),
    );
    expect(announcementsCall?.params).toEqual([
      "2026-12-26",
      "announcement",
      "2026-08-12",
    ]);
    expect(normalizeSql(announcementsCall?.text ?? "")).toContain(
      "a.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalizeSql(announcementsCall?.text ?? "")).toContain(
      "r.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );

    const summaryCall = calls.find(
      (call) =>
        normalizeSql(call.text).includes("COUNT(DISTINCT user_id)") &&
        !normalizeSql(call.text).includes("GROUP BY"),
    );
    expect(summaryCall?.params).toEqual([
      "111",
      "2026-08-12",
      "2026-12-26",
    ]);

    const rankingCall = calls.find((call) =>
      normalizeSql(call.text).includes("LEFT JOIN users"),
    );
    expect(rankingCall?.params).toEqual([
      "111",
      "2026-12-26",
      "2026-08-12",
      10,
    ]);
    expect(normalizeSql(rankingCall?.text ?? "")).toContain(
      "m.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
  });
});

describe("createNeonDataSource.announcements", () => {
  it("言語・reactions 並び替え・1時間グループ化 SQL と最大 100 件の LIMIT を適用する", async () => {
    const { sql, calls } = createFakeSql(() => [
      {
        message_id: "101",
        channel_id: "900",
        posted_at: "2026-12-25T15:00:00.000Z",
        author_name: "運営",
        excerpt: "告知",
        reaction_count: "2",
        unique_reactors: "1",
        reactions: [{ emoji: "👍", count: 2 }],
      },
    ]);
    const source = createNeonDataSource(sql);

    const data = await source.announcements(
      "111",
      FIXED_RANGE,
      "reactions",
      "ja",
    );

    expect(data.sort).toBe("reactions");
    expect(data.language).toBe("ja");
    expect(data.range).toEqual(FIXED_RANGE);
    expect(data.announcements).toHaveLength(1);
    expect(data.announcements[0].messageId).toBe("101");
    expect(data.announcements[0].reactions).toEqual([
      { emoji: "👍", count: 2 },
    ]);

    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain(
      "ORDER BY unique_reactors DESC, reaction_count DESC, f.posted_at DESC, f.message_id DESC",
    );
    expect(normalized).toContain("LIMIT $5");
    expect(normalized).toContain("a.deleted_at IS NULL");
    expect(normalized).toContain("a.kind = $2");
    expect(normalized).toContain("a.language = $3");
    expect(normalized).toContain("INTERVAL '1 hour'");
    expect(normalized).toContain("COUNT(DISTINCT r.user_id) AS unique_reactors");
    expect(normalized).toContain(
      "r.posted_at >= ($4::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalized).toContain(
      "r.posted_at < (($1::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(calls[0].params).toEqual([
      "2026-12-26",
      "announcement",
      "ja",
      "2026-12-20",
      100,
    ]);
  });

  it("newest 並び替え・英語タブ・all は 2026-08-12 を下限にする", async () => {
    const { sql, calls } = createFakeSql(() => []);
    const source = createNeonDataSource(sql);

    const data = await source.announcements("111", ALL_RANGE, "newest", "en");

    expect(data.announcements).toEqual([]);
    expect(data.language).toBe("en");
    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain("ORDER BY f.posted_at DESC, f.message_id DESC");
    expect(normalized).toContain("a.language = $3");
    expect(normalized).toContain(
      "a.posted_at >= ($4::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalized).toContain(
      "r.posted_at >= ($4::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(calls[0].params).toEqual([
      "2026-12-26",
      "announcement",
      "en",
      "2026-08-12",
      100,
    ]);
  });
});

describe("createNeonDataSource.events", () => {
  it("イベント告知だけを kind=event と言語で抽出し最大 100 件を返す", async () => {
    const { sql, calls } = createFakeSql(() => [
      {
        message_id: "501",
        channel_id: "2101",
        posted_at: "2026-12-25T15:00:00.000Z",
        author_name: "運営",
        excerpt: "イベント告知",
        reaction_count: "12",
        unique_reactors: "9",
        reactions: [{ emoji: "🎉", count: 12 }],
      },
    ]);
    const source = createNeonDataSource(sql);

    const data = await source.events("111", FIXED_RANGE, "newest", "ja");

    expect(data.range).toEqual(FIXED_RANGE);
    expect(data.sort).toBe("newest");
    expect(data.language).toBe("ja");
    expect(data.events).toHaveLength(1);
    expect(data.events[0].messageId).toBe("501");
    expect(data.events[0].url).toBe(
      "https://discord.com/channels/111/2101/501",
    );
    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain("a.kind = $2");
    expect(normalized).toContain("a.language = $3");
    expect(calls[0].params).toEqual([
      "2026-12-26",
      "event",
      "ja",
      "2026-12-20",
      100,
    ]);
  });
});

describe("createNeonDataSource.ranking", () => {
  it("期間内の発言数ランキングを返し、期間下限と並び替えを SQL に反映する", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("LEFT JOIN users")) {
        return [
          {
            user_id: "301",
            display_name: null,
            avatar_url: null,
            active_days: "5",
            message_count: "50",
          },
          {
            user_id: "302",
            display_name: "花子",
            avatar_url: "https://cdn.discordapp.com/avatars/302/b.png?size=128",
            active_days: "3",
            message_count: "10",
          },
        ];
      }
      throw new Error(`unexpected query: ${text}`);
    });
    const source = createNeonDataSource(sql);

    const data = await source.ranking("111", FIXED_RANGE);

    expect(data.range).toEqual(FIXED_RANGE);
    expect(data.ranking).toEqual([
      {
        userId: "301",
        displayName: "301",
        avatarUrl: null,
        activeDays: 5,
        messageCount: 50,
      },
      {
        userId: "302",
        displayName: "花子",
        avatarUrl: "https://cdn.discordapp.com/avatars/302/b.png?size=128",
        activeDays: 3,
        messageCount: 10,
      },
    ]);
    expect(calls).toHaveLength(1);
    expect(calls[0].params).toEqual(["111", "2026-12-26", "2026-12-20"]);
    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain("u.avatar_url AS avatar_url");
    expect(normalized).toContain(
      "ORDER BY message_count DESC, m.user_id ASC",
    );
    expect(normalized).not.toContain("HAVING");
    expect(normalized).not.toContain("LIMIT");
  });

  it("all も 2026-08-12 を下限にランキングを集計する", async () => {
    const { sql, calls } = createFakeSql(() => []);
    const source = createNeonDataSource(sql);

    const data = await source.ranking("111", ALL_RANGE);

    expect(data.ranking).toEqual([]);
    expect(calls[0].params).toEqual([
      "111",
      "2026-12-26",
      "2026-08-12",
    ]);
    expect(normalizeSql(calls[0].text)).toContain(
      "m.posted_at >= ($3::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
  });
});

describe("createNeonDataSource.daily", () => {
  it("日別発言数を返し、1時間グループ化した告知を JST 日付ごとにまとめる", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) {
        return [
          {
            message_id: "201",
            channel_id: "900",
            posted_at: "2026-12-25T00:00:00.000Z",
            author_name: "運営",
            excerpt: "告知A",
            reaction_count: "2",
            unique_reactors: "2",
            reactions: [],
          },
          {
            message_id: "202",
            channel_id: "900",
            posted_at: "2026-12-25T14:00:00.000Z",
            author_name: "運営",
            excerpt: "告知B",
            reaction_count: "3",
            unique_reactors: "2",
            reactions: [],
          },
          {
            message_id: "203",
            channel_id: "900",
            posted_at: "2026-12-25T15:30:00.000Z",
            author_name: "運営",
            excerpt: "告知C",
            reaction_count: "1",
            unique_reactors: "1",
            reactions: [],
          },
        ];
      }
      if (text.includes("AS date")) {
        return [
          { date: "2026-12-25", message_count: "5", active_users: "2" },
        ];
      }
      throw new Error(`unexpected query: ${text}`);
    });
    const source = createNeonDataSource(sql);

    const data = await source.daily("111", {
      key: "7",
      startDate: "2026-12-25",
      endDate: "2026-12-26",
    });

    expect(data.range).toEqual({
      key: "7",
      startDate: "2026-12-25",
      endDate: "2026-12-26",
    });
    expect(data.days).toEqual([
      {
        date: "2026-12-25",
        messageCount: 5,
        activeUsers: 2,
      },
      {
        date: "2026-12-26",
        messageCount: 0,
        activeUsers: 0,
      },
    ]);
    expect(data.announcementsByDate).toEqual({
      "2026-12-25": [
        {
          messageId: "201",
          excerpt: "告知A",
          reactionCount: 2,
          uniqueReactors: 2,
        },
        {
          messageId: "202",
          excerpt: "告知B",
          reactionCount: 3,
          uniqueReactors: 2,
        },
      ],
      "2026-12-26": [
        {
          messageId: "203",
          excerpt: "告知C",
          reactionCount: 1,
          uniqueReactors: 1,
        },
      ],
    });
    const announcementCall = calls.find((call) =>
      normalizeSql(call.text).includes("FROM announcements"),
    );
    expect(announcementCall?.params).toEqual([
      "2026-12-26",
      "announcement",
      "2026-12-25",
    ]);
    expect(normalizeSql(announcementCall?.text ?? "")).toContain(
      "ORDER BY f.posted_at ASC, f.message_id ASC",
    );
  });
});
