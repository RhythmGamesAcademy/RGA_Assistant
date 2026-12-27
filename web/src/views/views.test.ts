import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import { html } from "hono/html";
import { describe, expect, it } from "vitest";

import type { DateRange, HeatmapCell, PeriodKey } from "../analytics";
import type {
  AnnouncementItem,
  AnnouncementsData,
  DailyData,
  EventsData,
  OverviewData,
  RankingData,
} from "../types";
import { renderAnnouncementsPage } from "./announcements";
import { renderDailyPage } from "./daily";
import { renderEventsPage } from "./events";
import { PERIOD_LABELS, pageLayout } from "./layout";
import { renderLoginPage } from "./login";
import { renderOverviewPage } from "./overview";
import { renderRankingPage } from "./ranking";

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
      average: null,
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

function makeRankingItems(): RankingData["ranking"] {
  return [
    {
      userId: "u1",
      displayName: "Alice",
      avatarUrl: "https://cdn.discordapp.com/avatars/u1/abc.png?size=128",
      activeDays: 28,
      messageCount: 1842,
    },
    {
      userId: "u2",
      displayName: "Bob",
      avatarUrl: null,
      activeDays: 12,
      messageCount: 300,
    },
  ];
}

function makeOverview(): OverviewData {
  const heatmap = makeHeatmap();
  heatmap[1][7] = { weekday: 1, bucket: 7, average: 12.5, count: 4 };
  heatmap[0][5] = { weekday: 0, bucket: 5, average: 3, count: 2 };
  return {
    range: makeRange("30"),
    messageCount: 12840,
    activeUsers: 128,
    averageMessagesPerDay: 428,
    topDay: { date: "2026-12-25", messageCount: 900 },
    announcementCount: 5,
    daily: [
      {
        date: "2026-12-24",
        messageCount: 100,
        activeUsers: 12,
      },
      {
        date: "2026-12-25",
        messageCount: 200,
        activeUsers: 20,
      },
      {
        date: "2026-12-26",
        messageCount: 50,
        activeUsers: 8,
      },
    ],
    ranking: makeRankingItems(),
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
    averageMessagesPerDay: null,
    topDay: null,
    announcementCount: 0,
    daily: [],
    ranking: [],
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
    language: "ja",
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

function makeRankingData(
  overrides: Partial<RankingData> = {},
): RankingData {
  return {
    range: makeRange("30"),
    ranking: makeRankingItems(),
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
      },
      {
        date: "2026-12-25",
        messageCount: 1200,
        activeUsers: 25,
      },
      {
        date: "2026-12-26",
        messageCount: 0,
        activeUsers: 0,
      },
    ],
    announcementsByDate: {
      "2026-12-25": [
        {
          messageId: "1001",
          excerpt: "クリスマスイベント開催",
          reactionCount: 120,
          uniqueReactors: 100,
        },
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
    { active: "events", label: "イベント", href: "/events" },
    { active: "ranking", label: "ランキング", href: "/ranking" },
    { active: "daily", label: "日別データ", href: "/daily" },
  ] as const;

  it("ナビに5項目があり現在ページが aria-current=page になる", async () => {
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

  it("ナビに常連ページが残っていない", async () => {
    const out = await render(
      pageLayout("テスト", "overview", html`<p>本文</p>`),
    );
    expect(out).not.toContain('href="/regulars"');
    expect(out).not.toContain("常連");
  });

  it("インライン CSS のみでダーク/ライトテーマ・レスポンシブを含む", async () => {
    const out = await render(
      pageLayout("テスト", "overview", html`<p>本文</p>`),
    );
    expect(out).toContain("<!DOCTYPE html>");
    expect(out).toContain('<html lang="ja">');
    expect(out).toContain('<meta name="viewport"');
    expect(out).toContain('<meta name="color-scheme" content="dark light">');
    expect(out).toContain("<style>");
    expect(out).not.toMatch(/<link\b/i);
    expect(out).not.toMatch(/@import/i);
    expect(out).not.toMatch(/fonts\.googleapis|fonts\.gstatic|cdn\./i);
    expect(out).toContain("@media (max-width: 820px)");
    expect(out).toContain("@media (prefers-reduced-motion: reduce)");
    expect(out).toContain(":root[data-theme=\"light\"]");
    expect(out).toContain("--surface: #11141d");
    expect(out).toContain("--surface: #ffffff");
    expect(out).toContain("var(--surface)");
    expect(out).toContain('<form class="logout-form" method="post" action="/auth/logout">');
    expect(out).toContain("ログアウト");
  });

  it("テーマ切り替えボタンと保存スクリプトを含む", async () => {
    const out = await render(
      pageLayout("テスト", "overview", html`<p>本文</p>`),
    );
    expect(out).toContain('class="theme-toggle"');
    expect(out).toContain('type="button" data-theme-toggle');
    expect(out).toContain('aria-label="テーマを切り替え"');
    expect(out).toContain('<svg class="icon-sun"');
    expect(out).toContain('<svg class="icon-moon"');
    expect(out).toContain('localStorage.getItem("rga-theme")');
    expect(out).toContain('prefers-color-scheme: dark');
    expect(out).toContain('localStorage.setItem(KEY,next)');
    expect(out.match(/<script\b/g) ?? []).toHaveLength(2);
  });

  it("インラインスクリプトのハッシュが CSP の script-src に含まれる", async () => {
    const out = await render(
      pageLayout("テスト", "overview", html`<p>本文</p>`),
    );
    const scripts = [...out.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
      (match) => match[1],
    );
    expect(scripts).toHaveLength(2);

    const vercel = JSON.parse(
      readFileSync(new URL("../../vercel.json", import.meta.url), "utf8"),
    ) as {
      headers: {
        headers: { key: string; value: string }[];
      }[];
    };
    const csp = vercel.headers
      .flatMap((entry) => entry.headers)
      .find((header) => header.key === "Content-Security-Policy")?.value;
    expect(csp).toBeDefined();
    for (const script of scripts) {
      const hash = createHash("sha256")
        .update(script, "utf8")
        .digest("base64");
      expect(csp).toContain(`'sha256-${hash}'`);
    }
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
    expect(out).toContain('class="theme-toggle login-theme-toggle"');
    expect(out).toContain("data-theme-toggle");
    expect(out).not.toMatch(/<link\b/i);
    expect(out.match(/<script\b/g) ?? []).toHaveLength(2);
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
  it("活動量KPI・期間リンク・注記・ユーザー名を表示する", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", "rky"));
    expect(out).toContain("メッセージ数（30日）");
    expect(out).toContain("12,840");
    expect(out).toContain("発言者数");
    expect(out).toContain("128");
    expect(out).toContain("1日平均メッセージ数");
    expect(out).toContain("428.0");
    expect(out).toContain("活発な時間帯");
    expect(out).toContain("火曜 21-24時");
    expect(out).toContain("1日あたり平均 12.5件");
    expect(out).toContain("2026/12/25");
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
    expect(out).not.toContain("常連");
    expect(out).not.toContain("告知の平均リアクション");
  });

  it("userName が null のときはユーザー表示を出さない", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", null));
    expect(out).not.toContain('class="user-name"');
    expect(out).not.toContain(">null<");
    expect(out).not.toMatch(/NaN|undefined/);
    expect(out).toContain('<form class="logout-form" method="post" action="/auth/logout">');
  });

  it("告知マークなしの日別バーと活動量ヒートマップを表示する", async () => {
    const out = await render(renderOverviewPage(makeOverview(), "30", null));
    expect(out.match(/style="height:\d+%"/g) ?? []).toHaveLength(3);
    expect(out).toContain('<div class="bar" style="height:50%"></div>');
    expect(out).toContain('<div class="bar hot" style="height:100%"></div>');
    expect(out).toContain(
      '<div class="bar weekend" style="height:25%"></div>',
    );
    expect(out).not.toContain("ann-dot");
    expect(out).not.toContain("📣");
    expect(out).toContain("2026/12/25 メッセージ 200件");

    expect(out).toMatch(/<table[^>]*class="heat"/);
    expect(out).toContain('aria-label="活動量ヒートマップ"');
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
    expect(out).toContain(">12.5</td>");
    expect(out).toContain(">3.0</td>");
    expect(out).toContain("火曜 21-24時 1日あたり平均 12.5件（4日分）");
    expect(out).toContain("色が濃いほどメッセージ数が多い");
    expect(out).toContain("— はデータなし");
    expect(out).toContain("曜日 × 時間帯ごとの1日あたり平均メッセージ数（選択期間）");
    expect(out).not.toContain("告知の実績なし");
    expect(out).toContain('class="chart-scroll"');
  });

  it("発言数ランキングは最大10件、最新告知は最大5件でリンクを表示する", async () => {
    const data = makeOverview();
    data.ranking = Array.from({ length: 12 }, (_, i) => ({
      userId: `u${i + 1}`,
      displayName: `発言太郎${String(i + 1).padStart(2, "0")}`,
      avatarUrl: null,
      activeDays: 20 - i,
      messageCount: 100 + i,
    }));
    data.latestAnnouncements = Array.from({ length: 7 }, (_, i) =>
      makeAnnouncement({ messageId: `m${i + 1}`, excerpt: `告知本文-${i + 1}` }),
    );
    const out = await render(renderOverviewPage(data, "30", null));
    expect(out).toContain("発言太郎01");
    expect(out).toContain("発言太郎10");
    expect(out).not.toContain("発言太郎11");
    expect(out).not.toContain("発言太郎12");
    expect(out).toContain("告知本文-1");
    expect(out).toContain("告知本文-5");
    expect(out).not.toContain("告知本文-6");
    expect(out).not.toContain("告知本文-7");
    expect(out).not.toContain("リアクション");
    expect(out).not.toContain("ユニーク");
    expect(out).toContain('href="/ranking?days=30"');
    expect(out).toContain('href="/announcements"');
  });

  it("0件でも空の状態を表示して落ちない", async () => {
    const out = await render(renderOverviewPage(makeEmptyOverview(), "7", null));
    expect(out).toContain("告知はまだありません");
    expect(out).toContain("日別データはまだありません");
    expect(out).toContain("発言データがまだありません");
    expect(out).toContain("—");
    expect(out.match(/<td class="blank">—<\/td>/g) ?? []).toHaveLength(56);
    expect(out).not.toMatch(/NaN|undefined/);
    expect(out).toContain('href="/?days=7"');
  });

  it("表示名・抜粋・ユーザー名を HTML エスケープする", async () => {
    const data = makeOverview();
    data.ranking = [
      {
        userId: "evil",
        displayName: "<img src=x onerror=alert(1)>",
        avatarUrl: null,
        activeDays: 20,
        messageCount: 5,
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
    expect(out).not.toContain("<script>alert(1)");
    expect(out.match(/<script\b/g) ?? []).toHaveLength(2);
  });
});

describe("renderAnnouncementsPage", () => {
  it("投稿日時（JST）・抜粋・リアクションした人数と合計・Discord リンクを表示する", async () => {
    const out = await render(
      renderAnnouncementsPage(makeAnnouncementsData(), "30"),
    );
    expect(out).toContain("告知分析");
    expect(out).toContain("2026/12/25 12:17");
    expect(out).toContain("2026/12/26 00:30");
    expect(out).toContain("2件表示（最大100件）");
    expect(out).toContain("クリスマスイベント開催のお知らせ");
    expect(out).toContain("年末イベントの募集");
    expect(out).toContain("リアクションした人数 <strong>1,100人</strong>");
    expect(out).toContain("リアクション合計 <strong>1,234</strong>件");
    expect(out).toContain("リアクションした人数 <strong>43人</strong>");
    expect(out).toContain("リアクション合計 <strong>47</strong>件");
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
    expect(out).toContain("1時間以内の連続投稿は同じ告知として");
  });

  it("日本語/English タブを表示し、選択中タブと期間・並び替えリンクに言語を保つ", async () => {
    const out = await render(
      renderAnnouncementsPage(makeAnnouncementsData(), "30"),
    );
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=ja" class="active" aria-current="true">日本語</a>',
    );
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=en">English</a>',
    );
    expect(out).toContain(
      'href="/announcements?days=7&sort=reactions&lang=ja"',
    );
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=ja" class="active" aria-current="true">30日</a>',
    );
    expect(out).toContain(
      'href="/announcements?days=90&sort=reactions&lang=ja"',
    );
    expect(out).toContain(
      'href="/announcements?days=all&sort=reactions&lang=ja"',
    );
    expect(out).toContain(
      'href="/announcements?days=30&sort=newest&lang=ja"',
    );
    expect(out).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=ja" class="active" aria-current="true">リアクション順</a>',
    );
    expect(out).toContain(
      '<a href="/announcements" class="active" aria-current="page">告知分析</a>',
    );

    const englishOut = await render(
      renderAnnouncementsPage(
        makeAnnouncementsData({ language: "en" }),
        "30",
      ),
    );
    expect(englishOut).toContain(
      '<a href="/announcements?days=30&sort=reactions&lang=en" class="active" aria-current="true">English</a>',
    );
    expect(englishOut).toContain(
      'href="/announcements?days=30&sort=newest&lang=en"',
    );
    expect(englishOut).toContain(
      'href="/announcements?days=7&sort=reactions&lang=en"',
    );
    expect(englishOut).not.toMatch(
      /<a href="\/announcements\?days=30&sort=reactions&lang=ja"[^>]*aria-current/,
    );

    const newestOut = await render(
      renderAnnouncementsPage(
        makeAnnouncementsData({ sort: "newest" }),
        "7",
      ),
    );
    expect(newestOut).toContain(
      'href="/announcements?days=7&sort=reactions&lang=ja"',
    );
    expect(newestOut).toContain(
      '<a href="/announcements?days=7&sort=newest&lang=ja" class="active" aria-current="true">新着順</a>',
    );
    expect(newestOut).toContain(
      'href="/announcements?days=30&sort=newest&lang=ja"',
    );
    expect(newestOut).not.toMatch(
      /<a href="\/announcements\?days=7&sort=reactions&lang=ja"[^>]*aria-current/,
    );
  });

  it("0件のときは言語別の空メッセージとリンクを表示する", async () => {
    const out = await render(
      renderAnnouncementsPage(
        { range: makeRange("7"), sort: "newest", language: "ja", announcements: [] },
        "7",
      ),
    );
    expect(out).toContain("告知はまだありません");
    expect(out).toContain('href="/announcements?days=7&sort=reactions&lang=ja"');
    expect(out).toContain('href="/announcements?days=30&sort=newest&lang=ja"');
    expect(out).not.toMatch(/NaN|undefined/);

    const enOut = await render(
      renderAnnouncementsPage(
        { range: makeRange("7"), sort: "newest", language: "en", announcements: [] },
        "7",
      ),
    );
    expect(enOut).toContain("英語の告知はまだありません");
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
    expect(out).not.toContain("<script>alert(1)");
    expect(out.match(/<script\b/g) ?? []).toHaveLength(2);
  });
});

describe("renderEventsPage", () => {
  function makeEventsData(overrides: Partial<EventsData> = {}): EventsData {
    return {
      range: makeRange("30"),
      sort: "reactions",
      language: "ja",
      events: [
        makeAnnouncement({
          messageId: "5001",
          channelId: "2101",
          excerpt: "学園祭イベント開催",
          reactionCount: 88,
          uniqueReactors: 70,
          reactions: [{ emoji: "🎉", count: 88 }],
          url: "https://discord.com/channels/1/2101/5001",
        }),
      ],
      ...overrides,
    };
  }

  it("独立ページとしてイベント告知・言語タブ・期間・並び替えリンクを表示する", async () => {
    const out = await render(renderEventsPage(makeEventsData(), "30"));
    expect(out).toContain("<h1>イベント告知</h1>");
    expect(out).toContain("学園祭イベント開催");
    expect(out).toContain("1件表示（最大100件）");
    expect(out).toContain("イベント告知は通常の告知集計とは別枠です");
    expect(out).toContain(
      '<a href="/events?days=30&sort=reactions&lang=ja" class="active" aria-current="true">日本語</a>',
    );
    expect(out).toContain(
      '<a href="/events?days=30&sort=reactions&lang=en">English</a>',
    );
    expect(out).toContain('href="/events?days=7&sort=reactions&lang=ja"');
    expect(out).toContain(
      '<a href="/events?days=30&sort=reactions&lang=ja" class="active" aria-current="true">30日</a>',
    );
    expect(out).toContain(
      '<a href="/events?days=30&sort=reactions&lang=ja" class="active" aria-current="true">リアクション順</a>',
    );
    expect(out).toContain(
      '<a href="/events" class="active" aria-current="page">イベント</a>',
    );
    expect(out).toContain(
      'href="https://discord.com/channels/1/2101/5001"',
    );
  });

  it("英語タブでは English が選択状態になる", async () => {
    const out = await render(
      renderEventsPage(makeEventsData({ language: "en" }), "30"),
    );
    expect(out).toContain(
      '<a href="/events?days=30&sort=reactions&lang=en" class="active" aria-current="true">English</a>',
    );
    expect(out).toContain('href="/events?days=7&sort=reactions&lang=en"');
    expect(out).toContain('href="/events?days=30&sort=newest&lang=en"');
  });

  it("0件のときは空メッセージを表示し、入力をエスケープする", async () => {
    const empty = await render(
      renderEventsPage(
        { range: makeRange("7"), sort: "newest", language: "ja", events: [] },
        "7",
      ),
    );
    expect(empty).toContain("イベント告知はまだありません");
    expect(empty).not.toMatch(/NaN|undefined/);

    const enEmpty = await render(
      renderEventsPage(
        { range: makeRange("7"), sort: "newest", language: "en", events: [] },
        "7",
      ),
    );
    expect(enEmpty).toContain("英語のイベント告知はまだありません");

    const escaped = await render(
      renderEventsPage(
        makeEventsData({
          events: [
            makeAnnouncement({
              excerpt: "<script>alert(1)</script>",
              url: "javascript:alert(1)",
            }),
          ],
        }),
        "30",
      ),
    );
    expect(escaped).not.toContain("<script>alert(1)</script>");
    expect(escaped).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(escaped).not.toContain("javascript:alert(1)");
  });
});

describe("renderRankingPage", () => {
  it("期間内の発言数ランキングと期間リンクを表示する", async () => {
    const out = await render(renderRankingPage(makeRankingData(), "30"));
    expect(out).toContain("<h1>発言数ランキング</h1>");
    expect(out).toContain("Alice");
    expect(out).toContain("Bob");
    expect(out).toContain("1,842");
    expect(out).toContain("300");
    expect(out).toContain("28日");
    expect(out).toContain("12日");
    expect(out).toContain(
      'src="https://cdn.discordapp.com/avatars/u1/abc.png?size=128"',
    );
    expect(out).toContain('class="avatar-img" data-avatar-img');
    expect(out).toContain('loading="lazy"');
    expect(out).toContain('alt=""');
    expect(out).not.toContain("常連");
    expect(out).not.toContain("平均間隔");
    expect(out).toContain(
      '<a href="/ranking" class="active" aria-current="page">ランキング</a>',
    );
    expect(out).toContain('href="/ranking?days=7"');
    expect(out).toContain(
      '<a href="/ranking?days=30" class="active" aria-current="true">30日</a>',
    );
    expect(out).toContain('href="/ranking?days=90"');
    expect(out).toContain('href="/ranking?days=all"');
  });

  it("0件のときは空メッセージを表示する", async () => {
    const out = await render(
      renderRankingPage({ range: makeRange("7"), ranking: [] }, "7"),
    );
    expect(out).toContain("発言データがまだありません");
    expect(out).not.toMatch(/NaN|undefined/);
  });

  it("表示名を HTML エスケープする", async () => {
    const out = await render(
      renderRankingPage(
        {
          range: makeRange("30"),
          ranking: [
            {
              userId: "evil",
              displayName: "<img src=x onerror=alert(1)>",
              avatarUrl: "javascript:alert(1)",
              activeDays: 30,
              messageCount: 1,
            },
          ],
        },
        "30",
      ),
    );
    expect(out).not.toContain("<img src=x onerror=alert(1)>");
    expect(out).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(out).not.toMatch(/<img\b/i);
    expect(out).not.toContain("javascript:alert(1)");
  });

  it("Discord CDN 以外のアバターURLは画像にせず頭文字を表示する", async () => {
    const out = await render(
      renderRankingPage(
        {
          range: makeRange("30"),
          ranking: [
            {
              userId: "evil",
              displayName: "Evil",
              avatarUrl: "https://evil.example/avatar.png",
              activeDays: 30,
              messageCount: 1,
            },
            {
              userId: "js",
              displayName: "Script",
              avatarUrl: "javascript:alert(1)",
              activeDays: 30,
              messageCount: 1,
            },
          ],
        },
        "30",
      ),
    );
    expect(out).not.toMatch(/<img\b/i);
    expect(out).not.toContain("evil.example");
    expect(out).not.toContain("javascript:alert(1)");
    expect(out).toContain(
      '<span class="avatar" aria-hidden="true">E</span>',
    );
    expect(out).toContain(
      '<span class="avatar" aria-hidden="true">S</span>',
    );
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
    expect(out).toContain("リアクションした人数 100人");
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
            },
          ],
          announcementsByDate: {
            "2026-12-25": [
              {
                messageId: "1",
                excerpt: "<script>alert(1)</script>",
                reactionCount: 5,
                uniqueReactors: 4,
              },
            ],
          },
        },
        "7",
      ),
    );
    expect(out).not.toContain("<script>alert(1)</script>");
    expect(out).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).not.toContain("<script>alert(1)");
    expect(out.match(/<script\b/g) ?? []).toHaveLength(2);
  });
});
