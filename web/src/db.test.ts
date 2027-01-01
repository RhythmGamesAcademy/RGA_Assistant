import { describe, expect, it } from "vitest";

import type { DateRange } from "./analytics";
import {
  buildDailyPoints,
  computeAverageReactionCount,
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
          announcementReactionCount: 4,
        },
        {
          date: "2026-12-26",
          messageCount: 20,
          activeUsers: 4,
          announcementReactionCount: 8,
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
      announcementReactionCount: 0,
    });
    expect(points[2]).toEqual({
      date: "2026-12-22",
      messageCount: 10,
      activeUsers: 3,
      announcementReactionCount: 4,
    });
    expect(points[6]).toEqual({
      date: "2026-12-26",
      messageCount: 20,
      activeUsers: 4,
      announcementReactionCount: 8,
    });
  });

  it("固定期間でデータが 0 件でも全日 0 で埋める", () => {
    const points = buildDailyPoints([], FIXED_RANGE);
    expect(points).toHaveLength(7);
    expect(points.every((point) => point.messageCount === 0)).toBe(true);
    expect(points[0].date).toBe("2026-12-20");
    expect(points[6].date).toBe("2026-12-26");
  });

  it("all は取得できた最初の日から endDate までを補完する", () => {
    const points = buildDailyPoints(
      [
        {
          date: "2026-12-24",
          messageCount: 5,
          activeUsers: 2,
          announcementReactionCount: 1,
        },
        {
          date: "2026-12-26",
          messageCount: 7,
          activeUsers: 3,
          announcementReactionCount: 0,
        },
      ],
      ALL_RANGE,
    );

    expect(points).toEqual([
      {
        date: "2026-12-24",
        messageCount: 5,
        activeUsers: 2,
        announcementReactionCount: 1,
      },
      {
        date: "2026-12-25",
        messageCount: 0,
        activeUsers: 0,
        announcementReactionCount: 0,
      },
      {
        date: "2026-12-26",
        messageCount: 7,
        activeUsers: 3,
        announcementReactionCount: 0,
      },
    ]);
  });

  it("all でデータが 0 件なら空配列を返す", () => {
    expect(buildDailyPoints([], ALL_RANGE)).toEqual([]);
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

describe("computeAverageReactionCount", () => {
  it("告知 0 件なら null", () => {
    expect(computeAverageReactionCount([])).toBeNull();
  });

  it("2 件の平均を小数第 1 位で返す", () => {
    expect(computeAverageReactionCount([3, 4])).toBe(3.5);
  });

  it("小数第 1 位に四捨五入する", () => {
    expect(computeAverageReactionCount([1, 1, 2])).toBe(1.3);
  });
});

describe("createNeonDataSource.overview", () => {
  it("概要の集計結果・日別・ヒートマップ・直近告知を組み立てる", async () => {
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

    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) return announcementRows;
      if (text.includes("EXTRACT(ISODOW")) {
        return [
          { weekday: "1", bucket: "0", message_count: "12" },
          { weekday: "5", bucket: "7", message_count: "5" },
        ];
      }
      if (text.includes("LEFT JOIN users")) {
        return [
          {
            user_id: "301",
            display_name: "太郎",
            active_days: "15",
            message_count: "40",
          },
          {
            user_id: "302",
            display_name: "花子",
            active_days: "10",
            message_count: "12",
          },
        ];
      }
      if (text.includes("AS regulars")) return [{ count: "2" }];
      if (text.includes("ORDER BY message_count DESC")) {
        return [{ day: "2026-12-24", message_count: "12" }];
      }
      if (text.includes("GROUP BY 1")) {
        return [
          { date: "2026-12-22", message_count: "10", active_users: "3" },
          { date: "2026-12-26", message_count: "20", active_users: "4" },
        ];
      }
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
    expect(data.topDay).toEqual({ date: "2026-12-24", messageCount: 12 });
    expect(data.announcementCount).toBe(6);
    expect(data.averageReactionCount).toBe(2.5);
    expect(data.regularCount).toBe(2);
    expect(data.regulars).toEqual([
      {
        userId: "301",
        displayName: "太郎",
        activeDays: 15,
        messageCount: 40,
        averageIntervalDays: 2,
      },
      {
        userId: "302",
        displayName: "花子",
        activeDays: 10,
        messageCount: 12,
        averageIntervalDays: 3,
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
      announcementReactionCount: 8,
    });
    expect(data.daily.find((point) => point.date === "2026-12-25")).toEqual({
      date: "2026-12-25",
      messageCount: 0,
      activeUsers: 0,
      announcementReactionCount: 1,
    });
    expect(data.daily.find((point) => point.date === "2026-12-24")).toEqual({
      date: "2026-12-24",
      messageCount: 0,
      activeUsers: 0,
      announcementReactionCount: 2,
    });
    expect(data.heatmap).toHaveLength(7);
    expect(data.heatmap.every((row) => row.length === 8)).toBe(true);
    expect(data.heatmap[1][0]).toEqual({ weekday: 1, bucket: 0, count: 12 });
    expect(data.heatmap[5][7]).toEqual({ weekday: 5, bucket: 7, count: 5 });
    expect(
      data.heatmap.flat().filter((cell) => cell.count > 0),
    ).toHaveLength(2);
    expect(data.bestSlot).toEqual({ weekday: 1, bucket: 0, count: 12 });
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

    const messagesCalls = calls.filter((call) => {
      const normalized = normalizeSql(call.text);
      return (
        normalized.includes("FROM messages") && !normalized.includes("HAVING")
      );
    });
    expect(messagesCalls).toHaveLength(4);
    for (const call of messagesCalls) {
      expect(call.params).toEqual(["111", "2026-12-20", "2026-12-26"]);
    }
    const heatmapCall = calls.find((call) =>
      normalizeSql(call.text).includes("EXTRACT(ISODOW"),
    );
    expect(heatmapCall?.params).toEqual(["111", "2026-12-20", "2026-12-26"]);
    expect(normalizeSql(heatmapCall?.text ?? "")).toContain("GROUP BY 1, 2");
    expect(normalizeSql(heatmapCall?.text ?? "")).toContain(
      "AT TIME ZONE 'Asia/Tokyo'",
    );
    const regularsCalls = calls.filter((call) =>
      normalizeSql(call.text).includes("HAVING"),
    );
    for (const call of regularsCalls) {
      expect(call.params).toEqual(
        expect.arrayContaining(["111", "2026-11-27", "2026-12-26"]),
      );
    }
    const regularsListCall = calls.find((call) =>
      normalizeSql(call.text).includes("LEFT JOIN users"),
    );
    expect(regularsListCall?.params).toContain(10);
    const announcementCall = calls.find((call) =>
      normalizeSql(call.text).includes("FROM announcements"),
    );
    expect(announcementCall?.params).toEqual([
      "2026-12-26",
      "2026-12-20",
    ]);
    expect(normalizeSql(announcementCall?.text ?? "")).toContain(
      "a.deleted_at IS NULL",
    );
  });

  it("all はメッセージ集計に下限条件を付けない", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) return [];
      if (text.includes("LEFT JOIN users")) return [];
      if (text.includes("AS regulars")) return [{ count: "0" }];
      if (text.includes("ORDER BY message_count DESC")) return [];
      if (text.includes("GROUP BY 1")) return [];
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

    expect(data.daily).toEqual([]);
    expect(data.announcementCount).toBe(0);
    expect(data.averageReactionCount).toBeNull();
    expect(data.topDay).toBeNull();

    const announcementsCall = calls.find((call) =>
      normalizeSql(call.text).includes("FROM announcements"),
    );
    expect(announcementsCall?.params).toEqual(["2026-12-26"]);
    expect(normalizeSql(announcementsCall?.text ?? "")).not.toContain(
      "posted_at >=",
    );

    const summaryCall = calls.find(
      (call) =>
        normalizeSql(call.text).includes("FROM messages") &&
        normalizeSql(call.text).includes("COUNT(DISTINCT user_id)") &&
        !normalizeSql(call.text).includes("GROUP BY"),
    );
    expect(summaryCall?.params).toEqual(["111", "2026-12-26"]);

    const heatmapCall = calls.find((call) =>
      normalizeSql(call.text).includes("EXTRACT(ISODOW"),
    );
    expect(heatmapCall?.params).toEqual(["111", "2026-12-26"]);
    expect(normalizeSql(heatmapCall?.text ?? "")).not.toContain(
      "posted_at >=",
    );
  });

  it("明示した現在時刻を常連30日窓の基準日に使う", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("FROM announcements")) return [];
      if (text.includes("LEFT JOIN users")) return [];
      if (text.includes("AS regulars")) return [{ count: "0" }];
      if (text.includes("ORDER BY message_count DESC")) return [];
      if (text.includes("GROUP BY 1")) return [];
      if (text.includes("FROM messages")) {
        return [{ message_count: "0", active_users: "0" }];
      }
      throw new Error(`unexpected query: ${text}`);
    });
    const source = createNeonDataSource(
      sql,
      () => new Date("2026-12-26T00:00:00Z"),
    );

    await source.overview(
      "111",
      FIXED_RANGE,
      new Date("2026-12-20T03:00:00Z"),
    );

    const regularsCall = calls.find((call) =>
      normalizeSql(call.text).includes("HAVING"),
    );
    expect(regularsCall?.params).toEqual(
      expect.arrayContaining(["111", "2026-11-21", "2026-12-20"]),
    );
  });
});

describe("createNeonDataSource.announcements", () => {
  it("reactions 並び替えの SQL と最大 100 件の LIMIT を適用する", async () => {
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
      "all",
    );

    expect(data.sort).toBe("reactions");
    expect(data.language).toBe("all");
    expect(data.range).toEqual(FIXED_RANGE);
    expect(data.announcements).toHaveLength(1);
    expect(data.announcements[0].messageId).toBe("101");
    expect(data.announcements[0].reactions).toEqual([
      { emoji: "👍", count: 2 },
    ]);

    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain(
      "ORDER BY reaction_count DESC, a.posted_at DESC, a.message_id DESC",
    );
    expect(normalized).toContain("LIMIT $3");
    expect(normalized).toContain("a.deleted_at IS NULL");
    expect(normalized).toContain(
      "a.posted_at >= ($2::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(normalized).toContain(
      "a.posted_at < (($1::date + 1)::timestamp AT TIME ZONE 'Asia/Tokyo')",
    );
    expect(calls[0].params).toEqual(["2026-12-26", "2026-12-20", 100]);
  });

  it("newest 並び替えと all の下限なし条件", async () => {
    const { sql, calls } = createFakeSql(() => []);
    const source = createNeonDataSource(sql);

    const data = await source.announcements("111", ALL_RANGE, "newest", "all");

    expect(data.announcements).toEqual([]);
    const normalized = normalizeSql(calls[0].text);
    expect(normalized).toContain(
      "ORDER BY a.posted_at DESC, a.message_id DESC",
    );
    expect(normalized).not.toContain("posted_at >=");
    expect(calls[0].params).toEqual(["2026-12-26", 100]);
  });

  it("言語フィルターで投稿チャンネルから絞り込み、SQL の LIMIT 前に全件取得する", async () => {
    const rows = [
      {
        message_id: "1",
        channel_id: "1518532515353333862",
        posted_at: "2026-12-25T15:00:00.000Z",
        author_name: "運営",
        excerpt: "本日の告知",
        reaction_count: "1",
        unique_reactors: "1",
        reactions: [],
      },
      {
        message_id: "2",
        channel_id: "1551601251626651649",
        posted_at: "2026-12-25T14:00:00.000Z",
        author_name: "運営",
        excerpt: "Announcement for members",
        reaction_count: "2",
        unique_reactors: "1",
        reactions: [],
      },
      {
        message_id: "3",
        channel_id: "1518532515353333862",
        posted_at: "2026-12-25T13:00:00.000Z",
        author_name: "運営",
        excerpt: "Newイベントのお知らせ",
        reaction_count: "3",
        unique_reactors: "1",
        reactions: [],
      },
      {
        message_id: "4",
        channel_id: "900",
        posted_at: "2026-12-25T12:00:00.000Z",
        author_name: "運営",
        excerpt: "Unknown channel announcement",
        reaction_count: "4",
        unique_reactors: "1",
        reactions: [],
      },
    ];
    const { sql, calls } = createFakeSql(() => rows);
    const source = createNeonDataSource(sql);

    const english = await source.announcements(
      "111",
      FIXED_RANGE,
      "newest",
      "en",
    );
    expect(english.language).toBe("en");
    expect(english.announcements.map((item) => item.messageId)).toEqual(["2"]);

    const japanese = await source.announcements(
      "111",
      FIXED_RANGE,
      "newest",
      "ja",
    );
    expect(japanese.language).toBe("ja");
    expect(japanese.announcements.map((item) => item.messageId)).toEqual([
      "1",
      "3",
    ]);
    const normalized = normalizeSql(calls[0].text);
    expect(normalized).not.toContain("LIMIT");
    expect(calls[0].params).toEqual(["2026-12-26", "2026-12-20"]);
  });
});

describe("createNeonDataSource.regulars", () => {
  it("now の JST 今日から直近 30 日を計算し、平均間隔を付与する", async () => {
    const { sql, calls } = createFakeSql((text) => {
      if (text.includes("LEFT JOIN users")) {
        return [
          {
            user_id: "301",
            display_name: null,
            active_days: "12",
            message_count: "50",
          },
          {
            user_id: "302",
            display_name: "花子",
            active_days: "10",
            message_count: "10",
          },
        ];
      }
      if (text.includes("AS regulars")) return [{ count: "2" }];
      throw new Error(`unexpected query: ${text}`);
    });
    const source = createNeonDataSource(sql);

    const data = await source.regulars(
      "111",
      new Date("2026-12-25T15:00:00Z"),
    );

    expect(data.regularCount).toBe(2);
    expect(data.regulars).toEqual([
      {
        userId: "301",
        displayName: "301",
        activeDays: 12,
        messageCount: 50,
        averageIntervalDays: 2.5,
      },
      {
        userId: "302",
        displayName: "花子",
        activeDays: 10,
        messageCount: 10,
        averageIntervalDays: 3,
      },
    ]);
    for (const call of calls) {
      expect(call.params).toEqual(["111", "2026-11-27", "2026-12-26"]);
    }
    const listCall = calls.find((call) =>
      normalizeSql(call.text).includes("LEFT JOIN users"),
    );
    expect(normalizeSql(listCall?.text ?? "")).toContain(
      "ORDER BY active_days DESC, message_count DESC, m.user_id ASC",
    );
    expect(normalizeSql(listCall?.text ?? "")).toContain("HAVING COUNT(");
    expect(normalizeSql(listCall?.text ?? "")).toContain(">= 10");
    expect(normalizeSql(listCall?.text ?? "")).toContain("posted_at");
    expect(normalizeSql(listCall?.text ?? "")).not.toContain("LIMIT");
  });
});

describe("createNeonDataSource.daily", () => {
  it("日別発言数と告知リアクション合計を結合し、告知を JST 日付ごとにまとめる", async () => {
    const { sql } = createFakeSql((text) => {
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
      if (text.includes("GROUP BY 1")) {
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
        announcementReactionCount: 5,
      },
      {
        date: "2026-12-26",
        messageCount: 0,
        activeUsers: 0,
        announcementReactionCount: 1,
      },
    ]);
    expect(data.announcementsByDate).toEqual({
      "2026-12-25": [
        { messageId: "201", excerpt: "告知A", reactionCount: 2 },
        { messageId: "202", excerpt: "告知B", reactionCount: 3 },
      ],
      "2026-12-26": [
        { messageId: "203", excerpt: "告知C", reactionCount: 1 },
      ],
    });
  });
});
