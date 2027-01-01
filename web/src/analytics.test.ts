import { describe, expect, it } from "vitest";

import {
  announcementLanguageForChannel,
  averageIntervalDays,
  bestPostingSlot,
  buildHeatmap,
  ENGLISH_ANNOUNCEMENT_CHANNEL_ID,
  formatNumber,
  JAPANESE_ANNOUNCEMENT_CHANNEL_ID,
  jstDateTime,
  jstDateString,
  parseAnnouncementLanguage,
  parsePeriod,
  resolveRange,
} from "./analytics";
import type { DateRange, HeatmapCell, PeriodKey } from "./analytics";

function emptyHeatmap(): HeatmapCell[][] {
  return Array.from({ length: 7 }, (_, weekday) =>
    Array.from({ length: 8 }, (_, bucket) => ({
      weekday,
      bucket,
      average: null,
      count: 0,
    })),
  );
}

describe("jstDateString", () => {
  it("UTC 15:00 を JST の翌日として扱う", () => {
    expect(jstDateString(new Date("2026-12-25T15:00:00Z"))).toBe("2026-12-26");
  });

  it("JST の日付境界の直前は前日のまま", () => {
    expect(jstDateString(new Date("2026-12-25T14:59:59Z"))).toBe("2026-12-25");
  });

  it("年をまたぐ境界でも JST の日付を返す", () => {
    expect(jstDateString(new Date("2026-12-31T15:00:00Z"))).toBe("2027-01-01");
  });
});

describe("jstDateTime", () => {
  it("UTC の投稿日時を JST の日付・曜日・時刻に変換する", () => {
    expect(jstDateTime("2026-12-25T15:17:00Z")).toEqual({
      date: "2026-12-26",
      weekday: 5,
      hour: 0,
      label: "2026/12/26 00:17",
    });
  });

  it("月曜 0 時を weekday 0・hour 0 として返す", () => {
    expect(jstDateTime("2026-12-27T15:00:00Z")).toEqual({
      date: "2026-12-28",
      weekday: 0,
      hour: 0,
      label: "2026/12/28 00:00",
    });
  });

  it("日曜を weekday 6 として返す", () => {
    expect(jstDateTime("2026-12-26T15:00:00Z")).toEqual({
      date: "2026-12-27",
      weekday: 6,
      hour: 0,
      label: "2026/12/27 00:00",
    });
  });

  it("JST 23:59 は同じ日付の hour 23 になる", () => {
    expect(jstDateTime("2026-12-26T14:59:00Z")).toEqual({
      date: "2026-12-26",
      weekday: 5,
      hour: 23,
      label: "2026/12/26 23:59",
    });
  });
});

describe("parsePeriod", () => {
  it("有効な期間キーはそのまま返す", () => {
    expect(parsePeriod("7", "30")).toBe("7");
    expect(parsePeriod("30", "7")).toBe("30");
    expect(parsePeriod("90", "30")).toBe("90");
    expect(parsePeriod("all", "30")).toBe("all");
  });

  it("不正値や未指定は fallback を返す", () => {
    expect(parsePeriod("bad", "7")).toBe("7");
    expect(parsePeriod("", "30")).toBe("30");
    expect(parsePeriod(undefined, "90")).toBe("90");
    expect(parsePeriod(" 30", "7")).toBe("7");
  });
});

describe("parseAnnouncementLanguage", () => {
  it("有効な言語フィルターはそのまま返す", () => {
    expect(parseAnnouncementLanguage("all")).toBe("all");
    expect(parseAnnouncementLanguage("ja")).toBe("ja");
    expect(parseAnnouncementLanguage("en")).toBe("en");
  });

  it("不正値や未指定は all を返す", () => {
    expect(parseAnnouncementLanguage("mixed")).toBe("all");
    expect(parseAnnouncementLanguage("other")).toBe("all");
    expect(parseAnnouncementLanguage("")).toBe("all");
    expect(parseAnnouncementLanguage(undefined)).toBe("all");
  });
});

describe("announcementLanguageForChannel", () => {
  it("日本語の告知チャンネルは ja", () => {
    expect(
      announcementLanguageForChannel(JAPANESE_ANNOUNCEMENT_CHANNEL_ID),
    ).toBe("ja");
  });

  it("英語の告知チャンネルは en", () => {
    expect(announcementLanguageForChannel(ENGLISH_ANNOUNCEMENT_CHANNEL_ID)).toBe(
      "en",
    );
  });

  it("対象外のチャンネルは other", () => {
    expect(announcementLanguageForChannel("900")).toBe("other");
    expect(announcementLanguageForChannel("")).toBe("other");
  });
});

describe("resolveRange", () => {
  const now = new Date("2026-12-26T03:00:00Z");

  it("30日は JST 今日を終端に 29 日前を開始日にする", () => {
    expect(resolveRange("30", now)).toEqual<DateRange>({
      key: "30",
      startDate: "2026-11-27",
      endDate: "2026-12-26",
    });
  });

  it("7日は 6 日前を開始日にする", () => {
    expect(resolveRange("7", now)).toEqual<DateRange>({
      key: "7",
      startDate: "2026-12-20",
      endDate: "2026-12-26",
    });
  });

  it("90日は 89 日前を開始日にする", () => {
    expect(resolveRange("90", now)).toEqual<DateRange>({
      key: "90",
      startDate: "2026-09-28",
      endDate: "2026-12-26",
    });
  });

  it("all は startDate を null にする", () => {
    expect(resolveRange("all", now)).toEqual<DateRange>({
      key: "all",
      startDate: null,
      endDate: "2026-12-26",
    });
  });

  it("JST の日付境界をまたぐと終端日も進む", () => {
    expect(resolveRange("7", new Date("2026-12-26T14:59:59Z")).endDate).toBe(
      "2026-12-26",
    );
    expect(resolveRange("7", new Date("2026-12-26T15:00:00Z")).endDate).toBe(
      "2026-12-27",
    );
  });

  it("月をまたぐ開始日を正しく計算する", () => {
    expect(
      resolveRange("7", new Date("2026-03-01T03:00:00Z")).startDate,
    ).toBe("2026-02-23");
  });
});

describe("averageIntervalDays", () => {
  it("30 ÷ 発言日数を小数第1位に丸める", () => {
    expect(averageIntervalDays(28)).toBe(1.1);
    expect(averageIntervalDays(7)).toBe(4.3);
    expect(averageIntervalDays(10)).toBe(3);
  });

  it("発言日数が 0 以下なら null", () => {
    expect(averageIntervalDays(0)).toBeNull();
    expect(averageIntervalDays(-1)).toBeNull();
  });
});

describe("buildHeatmap", () => {
  it("7行×8列で、告知のない区画は average: null, count: 0", () => {
    const heatmap = buildHeatmap([]);
    expect(heatmap).toHaveLength(7);
    for (const [weekday, row] of heatmap.entries()) {
      expect(row).toHaveLength(8);
      for (const [bucket, cell] of row.entries()) {
        expect(cell).toEqual({ weekday, bucket, average: null, count: 0 });
      }
    }
  });

  it("JST の曜日と3時間区切りにリアクション平均を集計する", () => {
    const heatmap = buildHeatmap([
      // 月曜 01:30 JST
      { postedAt: "2026-12-27T16:30:00Z", reactionCount: 2 },
      // 月曜 02:00 JST
      { postedAt: "2026-12-27T17:00:00Z", reactionCount: 4 },
      // 月曜 03:00 JST（区画 1）
      { postedAt: "2026-12-27T18:00:00Z", reactionCount: 1 },
      // 火曜 01:00 JST（UTC では月曜）
      { postedAt: "2026-12-28T16:00:00Z", reactionCount: 4 },
      // 火曜 21:30 JST
      { postedAt: "2026-12-29T12:30:00Z", reactionCount: 5 },
      // 火曜 23:00 JST
      { postedAt: "2026-12-29T14:00:00Z", reactionCount: 7 },
    ]);

    expect(heatmap[0][0]).toEqual({
      weekday: 0,
      bucket: 0,
      average: 3,
      count: 2,
    });
    expect(heatmap[0][1]).toEqual({
      weekday: 0,
      bucket: 1,
      average: 1,
      count: 1,
    });
    expect(heatmap[1][0]).toEqual({
      weekday: 1,
      bucket: 0,
      average: 4,
      count: 1,
    });
    expect(heatmap[1][7]).toEqual({
      weekday: 1,
      bucket: 7,
      average: 6,
      count: 2,
    });

    const populated = heatmap.flat().filter((cell) => cell.count > 0);
    expect(populated).toHaveLength(4);
    expect(
      heatmap
        .flat()
        .filter((cell) => cell.count === 0)
        .every((cell) => cell.average === null),
    ).toBe(true);
  });

  it("各行の配列を共有しない", () => {
    const heatmap = buildHeatmap([]);
    expect(heatmap[0]).not.toBe(heatmap[1]);
    expect(heatmap[0][0]).not.toBe(heatmap[1][0]);
  });
});

describe("bestPostingSlot", () => {
  it("count > 0 の区画のうち平均が最大のセルを返す", () => {
    const heatmap = buildHeatmap([
      { postedAt: "2026-12-27T16:30:00Z", reactionCount: 2 },
      { postedAt: "2026-12-27T17:00:00Z", reactionCount: 4 },
      { postedAt: "2026-12-29T12:30:00Z", reactionCount: 5 },
      { postedAt: "2026-12-29T14:00:00Z", reactionCount: 7 },
    ]);
    const best = bestPostingSlot(heatmap);
    expect(best).toBe(heatmap[1][7]);
    expect(best).toMatchObject({
      weekday: 1,
      bucket: 7,
      average: 6,
      count: 2,
    });
  });

  it("同点は weekday → bucket の昇順で先頭を返す", () => {
    const heatmap = emptyHeatmap();
    heatmap[3][5] = { weekday: 3, bucket: 5, average: 4, count: 2 };
    heatmap[1][7] = { weekday: 1, bucket: 7, average: 4, count: 1 };
    heatmap[1][2] = { weekday: 1, bucket: 2, average: 4, count: 1 };
    expect(bestPostingSlot(heatmap)).toBe(heatmap[1][2]);
  });

  it("count が 0 の区画は平均が高くても対象外", () => {
    const heatmap = emptyHeatmap();
    heatmap[0][0] = { weekday: 0, bucket: 0, average: 999, count: 0 };
    heatmap[4][3] = { weekday: 4, bucket: 3, average: 2, count: 1 };
    expect(bestPostingSlot(heatmap)).toBe(heatmap[4][3]);
  });

  it("全区画が空なら null", () => {
    expect(bestPostingSlot(buildHeatmap([]))).toBeNull();
  });
});

describe("formatNumber", () => {
  it("3桁ごとにカンマを入れる", () => {
    expect(formatNumber(0)).toBe("0");
    expect(formatNumber(999)).toBe("999");
    expect(formatNumber(1000)).toBe("1,000");
    expect(formatNumber(1234567)).toBe("1,234,567");
    expect(formatNumber(-1234567)).toBe("-1,234,567");
  });
});

describe("PeriodKey", () => {
  it("4種類の期間キーを受け付ける", () => {
    const keys: PeriodKey[] = ["7", "30", "90", "all"];
    expect(keys).toHaveLength(4);
  });
});
