import { describe, expect, it } from "vitest";

import {
  bestPostingSlot,
  buildActivityHeatmap,
  formatNumber,
  jstDateTime,
  jstDateString,
  parseLanguage,
  parsePeriod,
  resolveRange,
  weekdayIndex,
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

  it("all は 2026-08-12 を開始日にする", () => {
    expect(resolveRange("all", now)).toEqual<DateRange>({
      key: "all",
      startDate: "2026-08-12",
      endDate: "2026-12-26",
    });
  });

  it("固定期間は開始日が 2026-08-12 より前にならない", () => {
    expect(
      resolveRange("90", new Date("2026-09-01T03:00:00Z")),
    ).toEqual<DateRange>({
      key: "90",
      startDate: "2026-08-12",
      endDate: "2026-09-01",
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
      resolveRange("7", new Date("2026-10-01T03:00:00Z")).startDate,
    ).toBe("2026-09-25");
  });
});

describe("parseLanguage", () => {
  it("en のみ英語として扱い、それ以外は日本語", () => {
    expect(parseLanguage("ja")).toBe("ja");
    expect(parseLanguage("en")).toBe("en");
    expect(parseLanguage("EN")).toBe("ja");
    expect(parseLanguage("")).toBe("ja");
    expect(parseLanguage(undefined)).toBe("ja");
  });
});

describe("weekdayIndex", () => {
  it("JST 日付を月曜0〜日曜6に変換する", () => {
    expect(weekdayIndex("2026-12-28")).toBe(0);
    expect(weekdayIndex("2026-12-27")).toBe(6);
    expect(weekdayIndex("2026-12-26")).toBe(5);
  });
});

describe("buildActivityHeatmap", () => {
  it("7行×8列で、該当曜日がない区画は average: null, count: 0", () => {
    const heatmap = buildActivityHeatmap([], []);
    expect(heatmap).toHaveLength(7);
    for (const [weekday, row] of heatmap.entries()) {
      expect(row).toHaveLength(8);
      for (const [bucket, cell] of row.entries()) {
        expect(cell).toEqual({ weekday, bucket, average: null, count: 0 });
      }
    }
  });

  it("曜日×3時間区切りのメッセージ数を曜日の出現日数で割って平均する", () => {
    const heatmap = buildActivityHeatmap(
      [
        { weekday: 0, bucket: 0, count: 6 },
        { weekday: 0, bucket: 1, count: 3 },
        { weekday: 1, bucket: 2, count: 4 },
      ],
      ["2026-12-21", "2026-12-28", "2026-12-22"],
    );
    expect(heatmap[0][0]).toEqual({
      weekday: 0,
      bucket: 0,
      average: 3,
      count: 2,
    });
    expect(heatmap[0][1]).toEqual({
      weekday: 0,
      bucket: 1,
      average: 1.5,
      count: 2,
    });
    expect(heatmap[1][2]).toEqual({
      weekday: 1,
      bucket: 2,
      average: 4,
      count: 1,
    });
    expect(heatmap[2][0]).toEqual({
      weekday: 2,
      bucket: 0,
      average: null,
      count: 0,
    });
  });

  it("範囲外の weekday / bucket は無視し、行配列を共有しない", () => {
    const heatmap = buildActivityHeatmap(
      [
        { weekday: -1, bucket: 0, count: 100 },
        { weekday: 7, bucket: 0, count: 100 },
        { weekday: 0, bucket: 8, count: 100 },
        { weekday: 0, bucket: 0, count: 2 },
      ],
      ["2026-12-21"],
    );
    expect(heatmap[0][0].average).toBe(2);
    expect(heatmap[6][7].average).toBeNull();
    expect(heatmap[0]).not.toBe(heatmap[1]);
    expect(heatmap[0][0]).not.toBe(heatmap[1][0]);
  });
});

describe("bestPostingSlot", () => {
  it("count > 0 の区画のうち平均が最大のセルを返す", () => {
    const heatmap = buildActivityHeatmap(
      [
        { weekday: 0, bucket: 0, count: 3 },
        { weekday: 1, bucket: 7, count: 12 },
      ],
      ["2026-12-21", "2026-12-28", "2026-12-22"],
    );
    const best = bestPostingSlot(heatmap);
    expect(best).toBe(heatmap[1][7]);
    expect(best).toMatchObject({
      weekday: 1,
      bucket: 7,
      average: 12,
      count: 1,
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
    expect(bestPostingSlot(buildActivityHeatmap([], []))).toBeNull();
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
