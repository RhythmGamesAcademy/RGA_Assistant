import { html } from "hono/html";
import { describe, expect, it } from "vitest";

import type { DateRange, HeatmapCell, PeriodKey } from "../analytics";
import type {
  AnnouncementItem,
  AnnouncementsData,
  DailyData,
  OverviewData,
  RegularsData,
} from "../types";
import { renderAnnouncementsPage } from "./announcements";
import { renderDailyPage } from "./daily";
import { PERIOD_LABELS, pageLayout } from "./layout";
import { renderLoginPage } from "./login";
import { renderOverviewPage } from "./overview";
import { renderRegularsPage } from "./regulars";

async function render(value: unknown): Promise<string> {
  return String(await value);
}

function makeRange(key: PeriodKey): DateRange {
  return { key, startDate: "2026-11-27", endDate: "2026-12-26" };
}

function makeHeatmap(): HeatmapCell[][] {
  return Array.from({ length: 7 }, (_, weekday) =>
    Array.from({ length: 8 }, (_, bucket) => ({
      weekday,
      bucket,
      count: 0,
    })),
  );
}

function makeAnnouncement(
  overrides: Partial<AnnouncementItem> = {},
): AnnouncementItem {
  return {
    messageId: "1001",
    channelId: "2001",
    postedAt: "2026-12-25T03:17:00.000Z",
    authorName: "運営",
    excerpt: "クリスマスイベント開催のお知らせ",
    reactionCount: 120,
    uniqueReactors: 110,
    reactions: [
      { emoji: "🎄", count: 120 },
      { emoji: "👍", count: 44 },
    ],
    url: "https://discord.com/channels/1/2001/1001",
    ...overrides,
  };
}

function makeOverview(): OverviewData {
  const heatmap = makeHeatmap();
  heatmap[1][7] = { weekday: 1, bucket: 7, count: 120 };
  heatmap[0][5] = { weekday: 0, bucket: 5, count: 41 };
  return {
    range: makeRange("30"),
    messageCount: 12840,
    activeUsers: 128,
    topDay: { date: "2026-12-25", messageCount: 900 },
    announcementCount: 5,
    averageReactionCount: 86,
    daily: [
      {
        date: "2026-12-24",
        messageCount: 100,
        activeUsers: 12,
        announcementReactionCount: 0,
      },
      {
        date: "2026-12-25",
        messageCount: 200,
        activeUsers: 20,
        announcementReactionCount: 120,
      },
      {
        date: "2026-12-26",
        messageCount: 50,
        activeUsers: 8,
        announcementReactionCount: 0,
      },
    ],
    regularCount: 34,
    regulars: [
      {
        userId: "u1",
        displayName: "Alice",
        activeDays: 28,
        messageCount: 1842,
        averageIntervalDays: 1.1,
      },
      {
        userId: "u2",
        displayName: "Bob",
        activeDays: 12,
        messageCount: 300,
        averageIntervalDays: 2.5,
      },
    ],
    heatmap,
    bestSlot: heatmap[1][7],
    latestAnnouncements: [makeAnnouncement()],
  };
}

function makeEmptyOverview(): OverviewData {
  return {
    range: makeRange("7"),
    messageCount: 0,
    activeUsers: 0,
    topDay: null,
    announcementCount: 0,
    averageReactionCount: null,
    daily: [],
    regularCount: 0,
    regulars: [],
    heatmap: makeHeatmap(),
    bestSlot: null,
    latestAnnouncements: [],
  };
}

function makeAnnouncementsData(
  overrides: Partial<AnnouncementsData> = {},
): AnnouncementsData {
  return {
    range: makeRange("30"),
    sort: "reactions",
    language: "all",
    announcements: [
      makeAnnouncement({
        messageId: "1001",
        channelId: "2001",
        postedAt: "2026-12-25T03:17:00.000Z",
        excerpt: "クリスマスイベント開催のお知らせ",
        reactionCount: 1234,
        uniqueReactors: 1100,
        reactions: [
          { emoji: "🎄", count: 1234 },
          { emoji: "👍", count: 44 },
        ],
        url: "https://discord.com/channels/1/2001/1001",
      }),
      makeAnnouncement({
        messageId: "1002",
        channelId: "2001",
        postedAt: "2026-12-25T15:30:00.000Z",
        excerpt: "年末イベントの募集",
        reactionCount: 47,
        uniqueReactors: 43,
        reactions: [{ emoji: "👀", count: 40 }],
        url: "https://discord.com/channels/1/2001/1002",
      }),
    ],
    ...overrides,
  };
}

function makeRegularsData(
  overrides: Partial<RegularsData> = {},
): RegularsData {
  return {
    regularCount: 2,
    regulars: [
      {
        userId: "u1",
        displayName: "Alice",
        activeDays: 28,
        messageCount: 1842,
        averageIntervalDays: 1.1,
      },
      {
        userId: "u2",
        displayName: "Bob",
        activeDays: 12,
        messageCount: 300,
        averageIntervalDays: 2.5,
      },
    ],
    ...overrides,
  };
}

function makeDailyData(overrides: Partial<DailyData> = {}): DailyData {
  return {
    range: makeRange("7"),
    days: [
      {
        date: "2026-12-24",
        messageCount: 100,
        activeUsers: 12,
        announcementReactionCount: 0,
      },
      {
        date: "2026-12-25",
        messageCount: 1200,
        activeUsers: 25,
        announcementReactionCount: 120,
      },
      {
        date: "2026-12-26",
        messageCount: 0,
        activeUsers: 0,
        announcementReactionCount: 0,
      },
    ],
    announcementsByDate: {
      "2026-12-25": [
        { messageId: "1001", excerpt: "クリスマスイベント開催", reactionCount: 120 },
      ],
      "2026-12-26": [],
    },
    ...overrides,
  };
}

describe("PERIOD_LABELS", () => {
  it("7日・30日・90日・全期間の順で定義されている", () => {
    expect(PERIOD_LABELS).toEqual([
      { key: "7", label: "7日" },
      { key: "30", label: "30日" },
      { key: "90", label: "90日" },
      { key: "all", label: "全期間" },
    ]);
  });
});

describe("pageLayout", () => {
  const pages = [
    { active: "overview", label: "概要", href: "/" },
    { active: "announcements", label: "告知分析", href: "/announcements" },
    { active: "regulars", label: "常連", href: "/regulars" },
    { active: "daily", label: "日別データ", href: "/daily" },
  ] as const;

  it("ナビに4項目があり現在ページが aria-current=page になる", async () => {
    for (const current of pages) {
      const out = await render(
        pageLayout("テスト", current.active, html`<p id="body-marker">本文</p>`),
      );
      for (const item of pages) {
        expect(out).toContain(item.label);
        if (item.href === current.href) {
          expect(out).toContain(
            `<a href="${item.href}" class="active" aria-current="page">${item.label}</a>`,
          );
        } else {
          expect(out).toContain(`<a href="${item.href}">${item.label}</a>`);
        }
      }
      expect(out).toContain('<p id="body-marker">本文</p>');
    }
  });

  it("インライン CSS のみでダークテーマ・白カード・レスポンシブを含む", async () => {
    const out = await render(
      pageLayout("テスト", "overview", html`<p>本文</p>`),
    );
    expect(out).toContain("<!DOCTYPE html>");
    expect(out).toContain('<html lang="ja">');
    expect(out).toContain('<meta name="viewport"');
    expect(out).toContain("<style>");
    expect(out).not.toMatch(/<link\b/i);
    expect(out).not.toMatch(/<script\b/i);
    expect(out).not.toMatch(/@import/i);
    expect(out).not.toMatch(/fonts\.googleapis|fonts\.gstatic|cdn\./i);
    expect(out).toContain("@media (max-width: 820px)");
    expect(out).toContain("background: #0f172a");
    expect(out).toContain("background: #fff");
    expect(out).not.toContain("Mincho");
    expect(out).toContain('<form class="logout-form" method="post" action="/auth/logout">');
    expect(out).toContain("ログアウト");
  });

  it("タイトルと本文をエスケープする", async () => {
    const out = await render(
      pageLayout("<b>タイトル</b>", "overview", "<script>alert(1)</script>"),
    );
    expect(out).not.toContain("<b>タイトル</b>");
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).toContain("&lt;b&gt;タイトル&lt;/b&gt;");
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
  });
});

describe("renderLoginPage", () => {
  it("Discord ログインへのリンクを表示する", async () => {
    const out = await render(renderLoginPage());
    expect(out).toContain('href="/auth/login"');
    expect(out).toContain("Discord");
    expect(out).not.toContain('role="alert"');
    expect(out).toContain("<style>");
    expect(out).not.toMatch(/<script\b|<link\b/i);
  });

  it("エラーメッセージを表示し HTML エスケープする", async () => {
    const out = await render(
      renderLoginPage("ログインに失敗しました <script>alert(1)</script>"),
    );
    expect(out).toContain("ログインに失敗しました");
    expect(out).toContain('role="alert"');
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).toContain('href="/auth/login"');
  });
});

describe("renderOverviewPage", () => {
  it("KPI・期間リンク・注記・ユーザー名を表示する", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", "rky"));
    expect(out).toContain("メッセージ数（30日）");
    expect(out).toContain("12,840");
    expect(out).toContain("発言者 128人");
    expect(out).toContain("2026/12/25");
    expect(out).toContain("常連");
    expect(out).toMatch(/34\s*<small>人<\/small>/);
    expect(out).toContain("直近30日（固定）");
    expect(out).toContain("告知の平均リアクション");
    expect(out).toContain("86.0");
    expect(out).toContain("チャットが多い時間帯");
    expect(out).toContain("火曜 21-24時");
    expect(out).toContain("発言 120件");
    expect(out).toContain('href="/?days=7"');
    expect(out).toContain(
      '<a href="/?days=30" class="active" aria-current="true">30日</a>',
    );
    expect(out).toContain('href="/?days=90"');
    expect(out).toContain('href="/?days=all"');
    expect(out).toContain("全期間");
    expect(out).toMatch(/<span class="user-name">rky<\/span>/);
    expect(out).toContain('<form class="logout-form" method="post" action="/auth/logout">');
    expect(out).toContain(
      '<a href="/" class="active" aria-current="page">概要</a>',
    );
  });

  it("userName が null のときはユーザー表示を出さない", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", null));
    expect(out).not.toContain('class="user-name"');
    expect(out).not.toContain(">null<");
    expect(out).not.toMatch(/NaN|undefined/);
    expect(out).toContain('<form class="logout-form" method="post" action="/auth/logout">');
  });

  it("告知マーク付きの日別バーとチャットのヒートマップを表示する", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", null));
    expect(out.match(/style="height:\d+%"/g) ?? []).toHaveLength(3);
    expect(out).toContain('<div class="bar" style="height:50%"></div>');
    expect(out).toContain('<div class="bar hot" style="height:100%"></div>');
    expect(out).toContain(
      '<div class="bar weekend" style="height:25%"></div>',
    );
    expect(out.match(/class="ann-dot"/g) ?? []).toHaveLength(1);
    expect(out).toContain("📣");
    expect(out).toContain("2026/12/25 メッセージ 200件");

    expect(out).toMatch(/<table[^>]*class="heat"/);
    for (const label of ["月", "火", "水", "木", "金", "土", "日"]) {
      expect(out).toContain(`<th scope="row">${label}</th>`);
    }
    for (const header of [
      "0-3",
      "3-6",
      "6-9",
      "9-12",
      "12-15",
      "15-18",
      "18-21",
      "21-24",
    ]) {
      expect(out).toContain(`<th scope="col">${header}</th>`);
    }
    expect(out.match(/<td class="blank">—<\/td>/g) ?? []).toHaveLength(54);
    expect(out).toContain(">120</td>");
    expect(out).toContain(">41</td>");
    expect(out).toContain("発言なし");
    expect(out).toContain("チャットのヒートマップ");
    expect(out).toContain("選択期間");
    expect(out).not.toContain("告知反応ヒートマップ");
    expect(out).not.toContain("過去の全告知");
    expect(out).toContain('class="chart-scroll"');
  });

  it("常連ランキングは最大10件、最新告知は最大5件でリンクを表示する", async () => {
    const data = makeOverview();
    data.regulars = Array.from({ length: 12 }, (_, i) => ({
      userId: `u${i + 1}`,
      displayName: `常連太郎${String(i + 1).padStart(2, "0")}`,
      activeDays: 20 - i,
      messageCount: 100 + i,
      averageIntervalDays: 1.5,
    }));
    data.latestAnnouncements = Array.from({ length: 7 }, (_, i) =>
      makeAnnouncement({ messageId: `m${i + 1}`, excerpt: `告知本文-${i + 1}` }),
    );
    const out = await render(renderOverviewPage(data, "30", null));
    expect(out).toContain("常連太郎01");
    expect(out).toContain("常連太郎10");
    expect(out).not.toContain("常連太郎11");
    expect(out).not.toContain("常連太郎12");
    expect(out).toContain("告知本文-1");
    expect(out).toContain("告知本文-5");
    expect(out).not.toContain("告知本文-6");
    expect(out).not.toContain("告知本文-7");
    expect(out).toContain("約1.5日");
    expect(out).toContain('href="/regulars"');
    expect(out).toContain('href="/announcements"');
  });

  it("0件でも空の状態を表示して落ちない", async () => {
    const out = await render(renderOverviewPage(makeEmptyOverview(), "7", null));
    expect(out).toContain("告知はまだありません");
    expect(out).toContain("日別データはまだありません");
    expect(out).toContain("常連はまだいません");
    expect(out).toContain("—");
    expect(out.match(/<td class="blank">—<\/td>/g) ?? []).toHaveLength(56);
    expect(out).not.toMatch(/NaN|undefined/);
    expect(out).toContain('href="/?days=7"');
  });

  it("表示名・抜粋・ユーザー名を HTML エスケープする", async () => {
    const data = makeOverview();
    data.regulars = [
      {
        userId: "evil",
        displayName: "<img src=x onerror=alert(1)>",
        activeDays: 20,
        messageCount: 5,
        averageIntervalDays: 1.5,
      },
    ];
    data.latestAnnouncements = [
      makeAnnouncement({ excerpt: "<script>alert(1)</script>" }),
    ];
    const out = await render(renderOverviewPage(data, "30", "<b>user</b>"));
    expect(out).not.toContain("<img src=x onerror=alert(1)>");
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).not.toContain("<b>user</b>");
    expect(out).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).toContain("&lt;b&gt;user&lt;/b&gt;");
    expect(out).not.toMatch(/<script\b/i);
  });
});

describe("renderAnnouncementsPage", () => {
  it("投稿日時（JST）・抜粋・リアクション数・ユニーク人数・Discord リンクを表示する", async () => {
    const out = await render(
      renderAnnouncementsPage(makeAnnouncementsData(), "30"),
    );
    expect(out).toContain("告知分析");
    expect(out).toContain("2026/12/25 12:17");
    expect(out).toContain("2026/12/26 00:30");
    expect(out).toContain("2件表示（最大100件）");
    expect(out).toContain("クリスマスイベント開催のお知らせ");
    expect(out).toContain("年末イベントの募集");
    expect(out).toContain("1,234");
    expect(out).toContain("1,100人");
    expect(out).toContain("47");
    expect(out).toContain("43人");
    expect(out).toMatch(
      /<a [^>]*href="https:\/\/discord\.com\/channels\/1\/2001\/1001"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/,
    );
    expect(out).toContain('href="https://discord.com/channels/1/2001/1002"');
    expect(out).toContain("🎄");
    expect(out).toContain("👍");
    expect(out).toContain("👀");
    expect(out).toContain(
      '<li><span class="emoji">🎄</span><span>1,234</span></li>',
    );
  });

  it("期間リンクと並び替えリンクが現在の選択を保つ", async () => {
    const out = await render(
      renderAnnouncementsPage(makeAnnouncementsData(), "30"),
    );
    expect(out).toContain('href="/announcements?days=7&sort=reactions"');
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions" class="active" aria-current="true">30日</a>',
    );
    expect(out).toContain('href="/announcements?days=90&sort=reactions"');
    expect(out).toContain('href="/announcements?days=all&sort=reactions"');
    expect(out).toContain('href="/announcements?days=30&sort=newest"');
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions" class="active" aria-current="true">リアクション順</a>',
    );
    expect(out).toContain(
      '<a href="/announcements" class="active" aria-current="page">告知分析</a>',
    );

    const newestOut = await render(
      renderAnnouncementsPage(
        makeAnnouncementsData({ sort: "newest" }),
        "7",
      ),
    );
    expect(newestOut).toContain('href="/announcements?days=7&sort=reactions"');
    expect(newestOut).toContain(
      '<a href="/announcements?days=7&sort=newest" class="active" aria-current="true">新着順</a>',
    );
    expect(newestOut).toContain('href="/announcements?days=30&sort=newest"');
    expect(newestOut).not.toMatch(
      /<a href="\/announcements\?days=7&sort=reactions"[^>]*aria-current/,
    );
  });

  it("言語の絞り込みリンクを表示し、選択中は他の条件と組み合わせて保つ", async () => {
    const allOut = await render(
      renderAnnouncementsPage(makeAnnouncementsData(), "30"),
    );
    expect(allOut).toContain(
      '<a href="/announcements?days=30&sort=reactions" class="active" aria-current="true">すべて</a>',
    );
    expect(allOut).toContain(
      'href="/announcements?days=30&sort=reactions&lang=ja"',
    );
    expect(allOut).toContain(
      'href="/announcements?days=30&sort=reactions&lang=en"',
    );
    expect(allOut).not.toContain("混合");
    expect(allOut).not.toContain("lang=mixed");

    const filteredOut = await render(
      renderAnnouncementsPage(
        makeAnnouncementsData({ language: "ja" }),
        "30",
      ),
    );
    expect(filteredOut).toContain(
      'href="/announcements?days=7&sort=reactions&lang=ja"',
    );
    expect(filteredOut).toContain(
      'href="/announcements?days=30&sort=newest&lang=ja"',
    );
    expect(filteredOut).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=ja" class="active" aria-current="true">日本語</a>',
    );
  });

  it("0件のときは空メッセージとリンクを表示する", async () => {
    const out = await render(
      renderAnnouncementsPage(
        {
          range: makeRange("7"),
          sort: "newest",
          language: "all",
          announcements: [],
        },
        "7",
      ),
    );
    expect(out).toContain("告知はまだありません");
    expect(out).toContain('href="/announcements?days=7&sort=reactions"');
    expect(out).toContain('href="/announcements?days=30&sort=newest"');
    expect(out).not.toMatch(/NaN|undefined/);

    const filteredOut = await render(
      renderAnnouncementsPage(
        {
          range: makeRange("7"),
          sort: "newest",
          language: "en",
          announcements: [],
        },
        "7",
      ),
    );
    expect(filteredOut).toContain("該当する告知はありません");
  });

  it("抜粋・表示名・絵文字をエスケープし、Discord 以外の URL はリンクにしない", async () => {
    const malicious = makeAnnouncementsData({
      announcements: [
        makeAnnouncement({
          excerpt: "<script>alert(1)</script>",
          authorName: "<img src=x onerror=alert(1)>",
          reactions: [{ emoji: "<img src=x onerror=alert(1)>", count: 3 }],
          url: "javascript:alert(1)",
        }),
        makeAnnouncement({
          messageId: "1002",
          excerpt: "正常な告知",
          url: 'https://evil.example/" onclick="alert(1)',
        }),
        makeAnnouncement({
          messageId: "1003",
          excerpt: "なりすましドメイン",
          url: "https://discord.com.evil.example/channels/1/2/3",
        }),
      ],
    });
    const out = await render(renderAnnouncementsPage(malicious, "30"));
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).not.toContain("<img src=x onerror=alert(1)>");
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(out).not.toContain("javascript:alert(1)");
    expect(out).not.toContain('onclick="alert(1)"');
    expect(out).not.toContain("discord.com.evil.example");
    expect(out.match(/href="#"/g) ?? []).toHaveLength(3);
    expect(out).not.toMatch(/<script\b/i);
  });
});

describe("renderRegularsPage", () => {
  it("基準と各人の発言日数・発言数・平均間隔を表示する", async () => {
    const out = await render(renderRegularsPage(makeRegularsData()));
    expect(out).toContain("直近30日で10日以上");
    expect(out).toContain("<h1>常連</h1>");
    expect(out).toContain("Alice");
    expect(out).toContain("Bob");
    expect(out).toContain("28 / 30日");
    expect(out).toContain("12 / 30日");
    expect(out).toContain("1,842");
    expect(out).toContain("300");
    expect(out).toContain("平均間隔");
    expect(out).toContain("約1.1日");
    expect(out).toContain("約2.5日");
    expect(out).toContain(
      '<a href="/regulars" class="active" aria-current="page">常連</a>',
    );
  });

  it("平均間隔が null の人は — を表示する", async () => {
    const out = await render(
      renderRegularsPage({
        regularCount: 1,
        regulars: [
          {
            userId: "u3",
            displayName: "Carol",
            activeDays: 10,
            messageCount: 0,
            averageIntervalDays: null,
          },
        ],
      }),
    );
    expect(out).toContain("Carol");
    expect(out).toContain("10 / 30日");
    expect(out).toContain(">—</td>");
    expect(out).not.toMatch(/NaN|undefined/);
  });

  it("0件のときは基準と空メッセージを表示する", async () => {
    const out = await render(
      renderRegularsPage({ regularCount: 0, regulars: [] }),
    );
    expect(out).toContain("直近30日で10日以上");
    expect(out).toContain("常連はまだいません");
    expect(out).not.toMatch(/NaN|undefined/);
  });

  it("表示名を HTML エスケープする", async () => {
    const out = await render(
      renderRegularsPage({
        regularCount: 1,
        regulars: [
          {
            userId: "evil",
            displayName: "<img src=x onerror=alert(1)>",
            activeDays: 30,
            messageCount: 1,
            averageIntervalDays: 1,
          },
        ],
      }),
    );
    expect(out).not.toContain("<img src=x onerror=alert(1)>");
    expect(out).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(out).not.toMatch(/<img\b/i);
  });
});

describe("renderDailyPage", () => {
  it("日付・件数・発言者数・告知一覧を表示する", async () => {
    const out = await render(renderDailyPage(makeDailyData(), "7"));
    expect(out).toContain("日別データ");
    expect(out).toContain("2026/12/24");
    expect(out).toContain("2026/12/25");
    expect(out).toContain("2026/12/26");
    expect(out).toContain("メッセージ 100件");
    expect(out).toContain("メッセージ 1,200件");
    expect(out).toContain("メッセージ 0件");
    expect(out).toContain("発言者 12人");
    expect(out).toContain("発言者 25人");
    expect(out).toContain("発言者 0人");
    expect(out).toContain("クリスマスイベント開催");
    expect(out).toContain("リアクション 120");
    expect(out.match(/この日の告知はありません/g) ?? []).toHaveLength(2);
    expect(out).toContain(
      '<a href="/daily?days=7" class="active" aria-current="true">7日</a>',
    );
    expect(out).toContain('href="/daily?days=30"');
    expect(out).toContain('href="/daily?days=90"');
    expect(out).toContain('href="/daily?days=all"');
    expect(out).toContain(
      '<a href="/daily" class="active" aria-current="page">日別データ</a>',
    );
  });

  it("0件のときは空メッセージを表示する", async () => {
    const out = await render(
      renderDailyPage(
        { range: makeRange("30"), days: [], announcementsByDate: {} },
        "30",
      ),
    );
    expect(out).toContain("日別データはまだありません");
    expect(out).toContain('href="/daily?days=30"');
    expect(out).not.toMatch(/NaN|undefined/);
  });

  it("告知の抜粋を HTML エスケープする", async () => {
    const out = await render(
      renderDailyPage(
        {
          range: makeRange("7"),
          days: [
            {
              date: "2026-12-25",
              messageCount: 10,
              activeUsers: 3,
              announcementReactionCount: 5,
            },
          ],
          announcementsByDate: {
            "2026-12-25": [
              {
                messageId: "1",
                excerpt: "<script>alert(1)</script>",
                reactionCount: 5,
              },
            ],
          },
        },
        "7",
      ),
    );
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).not.toMatch(/<script\b/i);
  });
});
