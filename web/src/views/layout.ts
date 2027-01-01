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
:root {
  color-scheme: dark;
  --board: #0f172a;
  --board-deep: #0a1322;
  --ink: #1a2536;
  --ink-deep: #16202e;
  --ink-soft: #556170;
  --paper: #fff;
  --rule: #d2d8e1;
  --rule-soft: #edf0f3;
  --shu: #c73c2c;
  --shu-deep: #a12d21;
  --shu-tint: #f8ebe7;
  --ai: #33557f;
  --ai-deep: #1f3a5f;
  --ochre: #c89b45;
  --font-display: "Noto Sans JP", "Yu Gothic UI", "Hiragino Kaku Gothic ProN", "Segoe UI", sans-serif;
  --font-body: "Noto Sans JP", "Yu Gothic UI", "Hiragino Kaku Gothic ProN", "Segoe UI", sans-serif;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
html { -webkit-text-size-adjust: 100%; }
body {
  font-family: var(--font-body);
  background: #0f172a;
  color: #e6e9ef;
  font-size: 14px;
  line-height: 1.65;
  min-height: 100vh;
  text-rendering: optimizeLegibility;
}
a { color: #24518a; text-underline-offset: 2px; }
a:hover { color: #17365f; }
a:focus-visible, button:focus-visible { outline: 2px solid var(--shu); outline-offset: 2px; }
.site-header a:focus-visible, .site-header button:focus-visible { outline-color: #f0c36d; }
.skip-link {
  position: absolute;
  left: 12px;
  top: -64px;
  z-index: 30;
  padding: 8px 12px;
  background: var(--paper);
  color: var(--ink);
  border: 1px solid var(--shu);
  border-radius: 3px;
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
}
.skip-link:focus { top: 12px; }
.site-header {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  padding: 11px 24px;
  background: var(--board-deep);
  border-bottom: 1px solid #24334c;
  box-shadow: 0 6px 18px rgba(2, 6, 23, 0.28);
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 16px;
  letter-spacing: 0.02em;
  color: #f5f2ea;
  text-decoration: none;
}
.brand:hover { color: #fff; }
.brand-mark {
  width: 32px;
  height: 32px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 3px;
  background: var(--shu);
  color: #fff;
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 700;
  line-height: 1;
  box-shadow: inset 0 0 0 2px var(--shu), inset 0 0 0 3px rgba(255, 255, 255, 0.55);
}
.main-nav { display: flex; gap: 2px; flex-wrap: wrap; }
.main-nav a {
  display: inline-flex;
  align-items: center;
  min-height: 40px;
  padding: 8px 12px;
  border-radius: 0;
  border-bottom: 2px solid transparent;
  color: #c3cedd;
  text-decoration: none;
  font-size: 13px;
  font-weight: 600;
  transition: color 140ms ease, border-color 140ms ease, background-color 140ms ease;
}
.main-nav a:hover { background: rgba(255, 255, 255, 0.06); color: #fff; }
.main-nav a.active { color: #fff; border-bottom-color: #e26a57; }
.header-user {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #c3cedd;
}
.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 4px 10px 4px 5px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid #2b3b55;
  color: #eef1f6;
  font-weight: 600;
}
.avatar {
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: 3px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--shu-tint);
  color: var(--shu-deep);
  border: 1px solid #e0b0a6;
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 700;
  line-height: 1;
}
.user-chip .avatar { background: var(--shu); color: #fff; border-color: #e08575; }
.user-suffix { color: #a9b6c8; font-weight: 400; }
.logout-form { margin: 0; display: inline-flex; }
.logout-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 36px;
  padding: 6px 12px;
  border-radius: 4px;
  border: 1px solid #33465f;
  background: #101c30;
  color: #dbe3ee;
  text-decoration: none;
  font-size: 12px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.logout-link:hover { background: #1a2a43; border-color: #4b6285; color: #fff; }
.page { max-width: 1180px; margin: 0 auto; padding: 28px 24px 56px; }
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  margin-bottom: 18px;
  border-bottom: 1px solid #24334c;
}
.page-head h1 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 0 5px;
  font-family: var(--font-display);
  font-size: 27px;
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1.25;
  color: #f7f4ec;
}
.page-head h1::before {
  content: "";
  flex: none;
  width: 5px;
  height: 25px;
  background: var(--shu);
  border-radius: 1px;
}
.page-head p { margin: 0; padding-left: 15px; font-size: 12px; color: #aebacb; }
.periods {
  display: inline-flex;
  border: 1px solid #33465f;
  border-radius: 5px;
  overflow: hidden;
  background: #0c1729;
}
.periods a, .sort-links a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 36px;
  padding: 7px 12px;
  border: 0;
  border-right: 1px solid #33465f;
  border-radius: 0;
  background: transparent;
  color: #cbd5e1;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 140ms ease, color 140ms ease;
}
.periods a:last-child, .sort-links a:last-child { border-right: 0; }
.periods a:hover, .sort-links a:hover { background: rgba(255, 255, 255, 0.08); color: #fff; }
.periods a.active, .sort-links a.active { background: var(--shu); color: #fff; }
.sort-links {
  display: inline-flex;
  align-items: center;
  border: 1px solid #33465f;
  border-radius: 5px;
  overflow: hidden;
  background: #0c1729;
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
  font-size: 12px;
  color: #aebacb;
}
.kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0;
  margin-bottom: 18px;
  background: #fff;
  color: var(--ink);
  border: 1px solid #cfd6df;
  border-top: 3px solid var(--ink);
  border-radius: 0 0 5px 5px;
  box-shadow: 0 16px 34px rgba(2, 6, 23, 0.3);
  overflow: hidden;
}
.panel, .ann-card, .day-card, .login-card {
  background: #fff;
  color: var(--ink);
  border: 1px solid var(--rule);
  border-radius: 5px;
  box-shadow: 0 14px 32px rgba(2, 6, 23, 0.26);
}
.kpi { padding: 15px 18px 16px; border-right: 1px solid var(--rule-soft); min-width: 0; }
.kpi:last-child { border-right: 0; }
.kpi .k-label { font-size: 12px; color: var(--ink-soft); margin-bottom: 7px; font-weight: 600; letter-spacing: 0.01em; }
.kpi .k-value {
  font-family: var(--font-display);
  font-size: 32px;
  font-weight: 700;
  color: var(--ink-deep);
  line-height: 1.12;
  letter-spacing: -0.01em;
  font-variant-numeric: tabular-nums;
}
.kpi .k-value small {
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-soft);
  margin-left: 4px;
  letter-spacing: 0;
}
.kpi .k-value-slot { font-size: 22px; line-height: 1.35; letter-spacing: 0; }
.kpi .k-sub { font-size: 12px; color: var(--ink-soft); margin-top: 7px; line-height: 1.55; }
.grid { display: grid; grid-template-columns: 1.55fr 1fr; gap: 14px; margin-bottom: 14px; }
.grid-even { display: grid; grid-template-columns: 1fr 1.15fr; gap: 14px; margin-bottom: 14px; }
.panel { padding: 18px 18px 16px; min-width: 0; }
.panel h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 3px;
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 700;
  letter-spacing: 0.01em;
  line-height: 1.35;
  color: var(--ink-deep);
}
.panel h2::before {
  content: "";
  flex: none;
  width: 7px;
  height: 7px;
  background: var(--shu);
  border-radius: 1px;
}
.panel .p-sub { font-size: 12px; color: var(--ink-soft); margin: 0 0 13px; }
.more-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 12px;
  padding-bottom: 1px;
  border-bottom: 1px solid rgba(36, 81, 138, 0.35);
  font-size: 12px;
  font-weight: 700;
  color: #24518a;
  text-decoration: none;
}
.more-link:hover { color: #17365f; border-bottom-color: currentColor; }
.chart-scroll { overflow-x: auto; overflow-y: hidden; padding-bottom: 2px; }
.chart {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 164px;
  padding-top: 22px;
  border-bottom: 1px solid #253b5c;
  border-top: 1px solid #dfe3e8;
  background-color: #fbfaf7;
  background-image: repeating-linear-gradient(
    to top,
    rgba(51, 85, 127, 0.12) 0,
    rgba(51, 85, 127, 0.12) 1px,
    transparent 1px,
    transparent 25%
  );
}
.bar-wrap {
  flex: 1 0 4px;
  min-width: 4px;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  align-items: center;
  height: 100%;
  position: relative;
}
.bar { width: 100%; max-width: 18px; border-radius: 2px 2px 0 0; background: #3f5f8a; }
.bar.weekend { background: var(--ochre); }
.bar.hot { background: var(--shu); }
.ann-dot {
  position: absolute;
  top: -19px;
  font-size: 10px;
  line-height: 1;
  padding: 1px 3px;
  border-radius: 3px;
  background: #fbe9e5;
  border: 1px solid #e4b7ad;
}
.chart-axis {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: var(--ink-soft);
  margin-top: 6px;
  font-variant-numeric: tabular-nums;
}
.legend { display: flex; gap: 14px; flex-wrap: wrap; align-items: center; font-size: 12px; color: #4d5968; margin-top: 11px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; }
.empty {
  font-size: 12px;
  color: var(--ink-soft);
  background: #f7f8fa;
  border: 1px dashed #c4ccd6;
  border-radius: 4px;
  padding: 16px;
  margin: 0;
  text-align: center;
}
.table-wrap { overflow-x: auto; }
table.data { width: 100%; border-collapse: collapse; font-size: 12.5px; }
table.data th {
  text-align: left;
  font-size: 11px;
  color: var(--ink-soft);
  font-weight: 700;
  letter-spacing: 0.02em;
  padding: 0 8px 8px;
  border-bottom: 1px solid #c9d0d9;
  white-space: nowrap;
}
table.data td {
  padding: 9px 8px;
  border-bottom: 1px solid var(--rule-soft);
  vertical-align: middle;
  color: #2d3a4b;
  font-variant-numeric: tabular-nums;
}
table.data tr:last-child td { border-bottom: none; }
table.data tbody tr:hover { background: #faf9f6; }
.nowrap { white-space: nowrap; }
.user { display: flex; align-items: center; gap: 8px; font-weight: 600; color: #1b2637; min-width: 0; }
.rate { font-weight: 700; color: var(--ink-deep); }
.bar-mini { height: 4px; width: 90px; max-width: 100%; border-radius: 2px; background: #e6eaef; margin-top: 5px; overflow: hidden; }
.bar-mini i { display: block; height: 100%; background: #3f5f8a; border-radius: 2px; }
.ann-title { max-width: 230px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.muted { color: var(--ink-soft); font-size: 12px; }
.heat { width: 100%; border-collapse: separate; border-spacing: 3px; font-size: 11px; color: #4d5968; font-variant-numeric: tabular-nums; }
.heat th { font-weight: 600; text-align: center; padding-bottom: 3px; white-space: nowrap; color: var(--ink-soft); }
.heat td { height: 28px; border-radius: 3px; text-align: center; font-weight: 700; font-size: 11px; }
.heat td.blank { background: #f1f3f5; color: #6c7685; }
.heat td.h1 { background: var(--shu-tint); color: #8a3225; }
.heat td.h2 { background: #efc6bc; color: #5b2118; }
.heat td.h3 { background: #b03d2e; color: #fff; }
.heat td.h4 { background: #8d2a1f; color: #fff; }
.ann-list { display: flex; flex-direction: column; gap: 14px; }
.ann-card { padding: 18px 20px; border-left: 3px solid var(--shu); }
.ann-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--ink-soft);
  margin-bottom: 9px;
  font-variant-numeric: tabular-nums;
}
.ann-card-head time { font-weight: 700; color: var(--ink-deep); }
.ann-card-head .author { font-weight: 600; color: #334155; }
.discord-link {
  margin-left: auto;
  padding-bottom: 1px;
  border-bottom: 1px solid rgba(36, 81, 138, 0.35);
  font-size: 12px;
  font-weight: 700;
  color: #24518a;
  text-decoration: none;
  white-space: nowrap;
}
.discord-link:hover { color: #17365f; border-bottom-color: currentColor; }
.ann-excerpt {
  margin: 0 0 11px;
  font-size: 14.5px;
  line-height: 1.8;
  color: var(--ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.ann-stats { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: var(--ink-soft); margin-bottom: 9px; }
.ann-stats strong {
  color: var(--ink-deep);
  font-family: var(--font-display);
  font-size: 14px;
  font-weight: 700;
  margin-left: 2px;
  font-variant-numeric: tabular-nums;
}
.reaction-list { display: flex; flex-wrap: wrap; gap: 6px; list-style: none; margin: 0; padding: 0; }
.reaction-list li {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 4px;
  background: #f7f5f0;
  border: 1px solid #e3ddd2;
  font-size: 12px;
  color: #334155;
  font-variant-numeric: tabular-nums;
}
.reaction-list .emoji { font-size: 13px; }
.day-list { display: flex; flex-direction: column; gap: 14px; }
.day-card { padding: 18px 20px; }
.day-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--rule-soft);
}
.day-head h2 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  color: var(--ink-deep);
  font-variant-numeric: tabular-nums;
}
.day-stats { display: flex; gap: 14px; flex-wrap: wrap; font-size: 12px; color: var(--ink-soft); font-variant-numeric: tabular-nums; }
.day-announcements { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.day-announcements li {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 14px;
  padding: 8px 0;
  border-bottom: 1px solid var(--rule-soft);
  font-size: 13px;
  color: var(--ink);
}
.day-announcements li:first-child { padding-top: 0; }
.day-announcements li:last-child { border-bottom: 0; padding-bottom: 0; }
.day-excerpt { overflow-wrap: anywhere; }
.ann-reactions { flex: none; font-size: 11px; color: #8f2a1e; font-weight: 700; white-space: nowrap; font-variant-numeric: tabular-nums; }
.day-empty { margin: 0; font-size: 12px; color: #6c7685; }
.login-wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px 16px; }
.login-card {
  width: 100%;
  max-width: 410px;
  padding: 32px 30px 30px;
  text-align: center;
  border-top: 3px solid var(--shu);
}
.login-card .brand-mark { width: 48px; height: 48px; margin: 0 auto 14px; font-size: 23px; border-radius: 4px; }
.login-card h1 {
  margin: 0 0 8px;
  font-family: var(--font-display);
  font-size: 21px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--ink-deep);
}
.login-card .lead { margin: 0 0 20px; font-size: 12.5px; color: var(--ink-soft); line-height: 1.8; }
.login-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 46px;
  padding: 11px 18px;
  border-radius: 4px;
  background: var(--ai-deep);
  color: #fff;
  font-weight: 700;
  text-decoration: none;
  transition: background-color 140ms ease;
}
.login-button:hover { background: #152c49; color: #fff; }
.login-error {
  margin: 0 0 16px;
  padding: 10px 12px;
  border-radius: 4px;
  background: var(--shu-tint);
  border: 1px solid #e0b0a6;
  color: #8a2a1e;
  font-size: 12px;
  text-align: left;
  overflow-wrap: anywhere;
}
.foot-note { font-size: 11.5px; color: #9aa9bd; margin-top: 18px; text-align: right; }
@media (max-width: 820px) {
  .site-header { padding: 10px 16px; gap: 10px; }
  .main-nav { order: 3; width: 100%; gap: 0; }
  .main-nav a { flex: 1 1 auto; justify-content: center; min-height: 44px; }
  .header-user { gap: 8px; }
  .logout-link { min-height: 44px; }
  .page { padding: 18px 14px 40px; }
  .page-head { align-items: flex-start; flex-direction: column; gap: 12px; padding-bottom: 12px; }
  .page-head h1 { font-size: 23px; }
  .page-head h1::before { height: 21px; }
  .periods a, .sort-links a { min-height: 44px; padding: 8px 12px; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .kpi { border-right: 0; border-bottom: 1px solid var(--rule-soft); }
  .kpi:nth-child(odd) { border-right: 1px solid var(--rule-soft); }
  .kpi:nth-last-child(-n+2) { border-bottom: 0; }
  .grid, .grid-even { grid-template-columns: 1fr; }
  .ann-title { max-width: 160px; }
  .discord-link { margin-left: 0; }
}
@media (max-width: 520px) {
  .brand { font-size: 14.5px; }
  .page-head h1 { font-size: 21px; }
  .kpis { grid-template-columns: 1fr; }
  .kpis .kpi { border-right: 0; border-bottom: 1px solid var(--rule-soft); }
  .kpis .kpi:last-child { border-bottom: 0; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    scroll-behavior: auto !important;
  }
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
<a class="skip-link" href="#main">本文へ移動</a>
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
<main class="page" id="main">
${body}
</main>
</body>
</html>`;
}
