import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import type { DateRange, PeriodKey } from "../analytics.js";

export type ActivePage = "overview" | "announcements" | "regulars" | "daily";

export const PERIOD_LABELS: { key: PeriodKey; label: string }[] = [
  { key: "7", label: "7日" },
  { key: "30", label: "30日" },
  { key: "90", label: "90日" },
  { key: "all", label: "全期間" },
];

export const WEEKDAY_LABELS: readonly string[] = [
  "月",
  "火",
  "水",
  "木",
  "金",
  "土",
  "日",
];

export const BUCKET_LABELS: readonly string[] = Array.from(
  { length: 8 },
  (_, bucket) => `${bucket * 3}-${bucket * 3 + 3}`,
);

export function bucketLabel(bucket: number): string {
  return `${bucket * 3}-${bucket * 3 + 3}時`;
}

export function periodLabel(key: PeriodKey): string {
  return PERIOD_LABELS.find((item) => item.key === key)?.label ?? key;
}

export function formatDateLabel(date: string): string {
  return date.replaceAll("-", "/");
}

/** "YYYY-MM-DD" -> "M/D" for chart axes. */
export function formatShortDate(date: string): string {
  const month = Number(date.slice(5, 7));
  const day = Number(date.slice(8, 10));
  if (!Number.isFinite(month) || !Number.isFinite(day)) {
    return date;
  }
  return `${month}/${day}`;
}

export function rangeSubtitle(range: DateRange, selected: PeriodKey): string {
  const end = formatDateLabel(range.endDate);
  if (range.startDate === null) {
    return `全期間（${end} までの集計）・時刻はすべて JST`;
  }
  return `直近${periodLabel(selected)}（${formatDateLabel(range.startDate)} 〜 ${end}）・時刻はすべて JST`;
}

export function formatAverage(value: number | null): string {
  if (value === null || !Number.isFinite(value)) {
    return "—";
  }
  return value.toFixed(1);
}

export function formatIntervalDays(value: number | null): string {
  if (value === null || !Number.isFinite(value)) {
    return "—";
  }
  return `約${value.toFixed(1)}日`;
}

/** First character of a display name, used as an avatar initial. */
export function initialOf(name: string): string {
  return Array.from(name.trim())[0]?.toUpperCase() ?? "?";
}

/**
 * Only allow Discord channel links. Anything else (javascript:, lookalike
 * hosts, malformed values) collapses to "#" instead of reaching an href.
 */
export function safeDiscordUrl(url: string): string {
  try {
    const parsed = new URL(url);
    if (
      parsed.protocol === "https:" &&
      (parsed.hostname === "discord.com" ||
        parsed.hostname.endsWith(".discord.com"))
    ) {
      return url;
    }
  } catch {
    // fall through to "#"
  }
  return "#";
}

export function activeDaysPercent(activeDays: number): number {
  if (!Number.isFinite(activeDays)) {
    return 0;
  }
  return Math.min(100, Math.max(0, Math.round((activeDays / 30) * 100)));
}

const NAV_ITEMS: ReadonlyArray<{
  key: ActivePage;
  href: string;
  label: string;
}> = [
  { key: "overview", href: "/", label: "概要" },
  { key: "announcements", href: "/announcements", label: "告知分析" },
  { key: "regulars", href: "/regulars", label: "常連" },
  { key: "daily", href: "/daily", label: "日別データ" },
];

export const DOCUMENT_STYLES = html`<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "Noto Sans JP", "Yu Gothic UI", "Hiragino Kaku Gothic ProN", "Segoe UI", sans-serif;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 14px;
  line-height: 1.5;
  min-height: 100vh;
}
a { color: #6366f1; }
.site-header {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  padding: 13px 24px;
  background: #0b1220;
  border-bottom: 1px solid #1e293b;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  font-size: 16px;
  color: #f8fafc;
  text-decoration: none;
}
.brand:hover { color: #fff; }
.brand-mark {
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 9px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
}
.main-nav { display: flex; gap: 4px; flex-wrap: wrap; }
.main-nav a {
  padding: 7px 12px;
  border-radius: 8px;
  color: #cbd5e1;
  text-decoration: none;
  font-size: 13px;
  font-weight: 600;
}
.main-nav a:hover { background: rgba(99, 102, 241, 0.18); color: #fff; }
.main-nav a.active { background: #4f46e5; color: #fff; }
.header-user {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #cbd5e1;
}
.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px 4px 5px;
  border-radius: 999px;
  background: rgba(99, 102, 241, 0.18);
  color: #e0e7ff;
  font-weight: 600;
}
.avatar {
  width: 22px;
  height: 22px;
  flex: none;
  border-radius: 50%;
  background: #c7d2fe;
  color: #3730a3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
}
.user-suffix { color: #cbd5e1; font-weight: 400; }
.logout-form { margin: 0; display: inline-flex; }
.logout-link {
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid #334155;
  background: #111827;
  color: #e2e8f0;
  text-decoration: none;
  font-size: 12px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
}
.logout-link:hover { background: #1e293b; color: #fff; }
.page { max-width: 1180px; margin: 0 auto; padding: 24px 24px 48px; }
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.page-head h1 { margin: 0 0 4px; font-size: 22px; color: #f8fafc; }
.page-head p { margin: 0; font-size: 12px; color: #94a3b8; }
.periods { display: flex; gap: 6px; flex-wrap: wrap; }
.periods a, .sort-links a {
  padding: 6px 11px;
  border-radius: 8px;
  border: 1px solid #334155;
  background: #111827;
  color: #cbd5e1;
  font-size: 12px;
  text-decoration: none;
}
.periods a:hover, .sort-links a:hover { border-color: #6366f1; color: #fff; }
.periods a.active, .sort-links a.active {
  background: #4f46e5;
  border-color: #4f46e5;
  color: #fff;
  font-weight: 700;
}
.sort-links { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; font-size: 12px; color: #94a3b8; }
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.kpi, .panel, .ann-card, .day-card, .login-card {
  background: #fff;
  color: #1f2937;
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  box-shadow: 0 10px 30px rgba(2, 6, 23, 0.35);
}
.kpi { padding: 14px 16px; }
.kpi .k-label { font-size: 11px; color: #6b7280; margin-bottom: 6px; font-weight: 600; }
.kpi .k-value { font-size: 26px; font-weight: 800; color: #111827; line-height: 1.15; }
.kpi .k-value small { font-size: 12px; font-weight: 600; color: #6b7280; margin-left: 3px; }
.kpi .k-value-slot { font-size: 20px; }
.kpi .k-sub { font-size: 11px; color: #6b7280; margin-top: 6px; line-height: 1.5; }
.grid { display: grid; grid-template-columns: 1.55fr 1fr; gap: 12px; margin-bottom: 12px; }
.grid-even { display: grid; grid-template-columns: 1fr 1.15fr; gap: 12px; margin-bottom: 12px; }
.panel { padding: 16px; min-width: 0; }
.panel h2 { margin: 0 0 2px; font-size: 15px; color: #111827; }
.panel .p-sub { font-size: 11px; color: #6b7280; margin: 0 0 12px; }
.more-link { display: inline-block; margin-top: 12px; font-size: 12px; font-weight: 600; color: #4f46e5; text-decoration: none; }
.more-link:hover { text-decoration: underline; }
.chart-scroll { overflow-x: auto; overflow-y: hidden; padding-bottom: 2px; }
.chart { display: flex; align-items: flex-end; gap: 4px; height: 160px; padding-top: 18px; border-bottom: 1px solid #e5e7eb; }
.bar-wrap { flex: 1 0 4px; min-width: 4px; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; height: 100%; position: relative; }
.bar { width: 100%; max-width: 18px; border-radius: 4px 4px 0 0; background: #c7d2fe; }
.bar.weekend { background: #fbcfe8; }
.bar.hot { background: #6366f1; }
.ann-dot { position: absolute; top: -16px; font-size: 11px; line-height: 1; }
.chart-axis { display: flex; justify-content: space-between; font-size: 10px; color: #9ca3af; margin-top: 4px; }
.legend { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: #6b7280; margin-top: 10px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
.empty {
  font-size: 12px;
  color: #6b7280;
  background: #f9fafb;
  border: 1px dashed #d1d5db;
  border-radius: 10px;
  padding: 14px;
  margin: 0;
  text-align: center;
}
.table-wrap { overflow-x: auto; }
table.data { width: 100%; border-collapse: collapse; font-size: 12px; }
table.data th {
  text-align: left;
  font-size: 10px;
  color: #9ca3af;
  font-weight: 600;
  padding: 0 6px 6px;
  border-bottom: 1px solid #f3f4f6;
  white-space: nowrap;
}
table.data td { padding: 8px 6px; border-bottom: 1px solid #f3f4f6; vertical-align: middle; color: #374151; }
table.data tr:last-child td { border-bottom: none; }
.nowrap { white-space: nowrap; }
.user { display: flex; align-items: center; gap: 7px; font-weight: 600; color: #1f2937; min-width: 0; }
.rate { font-weight: 700; color: #111827; }
.bar-mini { height: 5px; width: 90px; max-width: 100%; border-radius: 3px; background: #e5e7eb; margin-top: 4px; overflow: hidden; }
.bar-mini i { display: block; height: 100%; background: #6366f1; border-radius: 3px; }
.ann-title { max-width: 230px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.muted { color: #6b7280; font-size: 11px; }
.heat { width: 100%; border-collapse: separate; border-spacing: 3px; font-size: 10px; color: #6b7280; }
.heat th { font-weight: 600; text-align: center; padding-bottom: 2px; white-space: nowrap; }
.heat td { height: 26px; border-radius: 5px; text-align: center; font-weight: 700; font-size: 10px; }
.heat td.blank { background: #f3f4f6; color: #9ca3af; }
.heat td.h1 { background: #eef2ff; color: #4338ca; }
.heat td.h2 { background: #c7d2fe; color: #312e81; }
.heat td.h3 { background: #818cf8; color: #fff; }
.heat td.h4 { background: #4f46e5; color: #fff; }
.ann-list { display: flex; flex-direction: column; gap: 12px; }
.ann-card { padding: 16px; }
.ann-card-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: #6b7280; margin-bottom: 8px; }
.ann-card-head time { font-weight: 700; color: #111827; }
.ann-card-head .author { font-weight: 600; color: #374151; }
.discord-link { margin-left: auto; font-size: 12px; font-weight: 600; color: #4f46e5; text-decoration: none; white-space: nowrap; }
.discord-link:hover { text-decoration: underline; }
.ann-excerpt { margin: 0 0 10px; font-size: 14px; line-height: 1.7; color: #111827; white-space: pre-wrap; overflow-wrap: anywhere; }
.ann-stats { display: flex; gap: 14px; flex-wrap: wrap; font-size: 12px; color: #6b7280; margin-bottom: 8px; }
.ann-stats strong { color: #111827; font-size: 14px; }
.reaction-list { display: flex; flex-wrap: wrap; gap: 6px; list-style: none; margin: 0; padding: 0; }
.reaction-list li { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border-radius: 999px; background: #f3f4f6; font-size: 12px; color: #374151; }
.reaction-list .emoji { font-size: 13px; }
.day-list { display: flex; flex-direction: column; gap: 12px; }
.day-card { padding: 16px; }
.day-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.day-head h2 { margin: 0; font-size: 16px; color: #111827; }
.day-stats { display: flex; gap: 12px; flex-wrap: wrap; font-size: 12px; color: #6b7280; }
.day-announcements { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.day-announcements li { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; padding: 8px 10px; border-radius: 8px; background: #f9fafb; font-size: 13px; color: #111827; }
.day-excerpt { overflow-wrap: anywhere; }
.ann-reactions { flex: none; font-size: 11px; color: #4f46e5; font-weight: 700; white-space: nowrap; }
.day-empty { margin: 0; font-size: 12px; color: #9ca3af; }
.login-wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; }
.login-card { width: 100%; max-width: 400px; padding: 28px; text-align: center; }
.login-card .brand-mark { width: 44px; height: 44px; margin: 0 auto 12px; font-size: 20px; border-radius: 12px; }
.login-card h1 { margin: 0 0 6px; font-size: 19px; color: #111827; }
.login-card .lead { margin: 0 0 18px; font-size: 12px; color: #6b7280; line-height: 1.7; }
.login-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  padding: 11px 18px;
  border-radius: 10px;
  background: #5865f2;
  color: #fff;
  font-weight: 700;
  text-decoration: none;
}
.login-button:hover { background: #4752c4; }
.login-error {
  margin: 0 0 16px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  font-size: 12px;
  text-align: left;
  overflow-wrap: anywhere;
}
.foot-note { font-size: 11px; color: #64748b; margin-top: 16px; text-align: right; }
@media (max-width: 820px) {
  .site-header { padding: 12px 16px; gap: 10px; }
  .main-nav { order: 3; width: 100%; }
  .page { padding: 16px 14px 40px; }
  .page-head { align-items: flex-start; flex-direction: column; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid, .grid-even { grid-template-columns: 1fr; }
  .ann-title { max-width: 160px; }
  .discord-link { margin-left: 0; }
}
@media (max-width: 520px) {
  .kpis { grid-template-columns: 1fr; }
}
</style>`;

export function pageLayout(
  title: string,
  active: ActivePage,
  body: unknown,
  userName: string | null = null,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  return html`<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title} | RGA 運営ダッシュボード</title>
${DOCUMENT_STYLES}
</head>
<body>
<header class="site-header">
  <a class="brand" href="/"><span class="brand-mark" aria-hidden="true">R</span>RGA 運営ダッシュボード</a>
  <nav class="main-nav" aria-label="メインナビゲーション">
    ${NAV_ITEMS.map((item) =>
      item.key === active
        ? html`<a href="${item.href}" class="active" aria-current="page">${item.label}</a>`
        : html`<a href="${item.href}">${item.label}</a>`,
    )}
  </nav>
  <div class="header-user">
    ${userName !== null
      ? html`<span class="user-chip"><span class="avatar" aria-hidden="true">${initialOf(userName)}</span><span class="user-name">${userName}</span><span class="user-suffix">さん</span></span>`
      : ""}
    <form class="logout-form" method="post" action="/auth/logout">
      <button class="logout-link" type="submit">ログアウト</button>
    </form>
  </div>
</header>
<main class="page">
${body}
</main>
</body>
</html>`;
}
