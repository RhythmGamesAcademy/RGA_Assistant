import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import type {
  AnnouncementLanguage,
  DateRange,
  PeriodKey,
} from "../analytics.js";

export type ActivePage =
  | "overview"
  | "announcements"
  | "events"
  | "ranking"
  | "daily";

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
  if (selected === "all") {
    if (range.startDate === null) {
      return `全期間（${end} までの集計）・時刻はすべて JST`;
    }
    return `全期間（${formatDateLabel(range.startDate)} 〜 ${end} までの集計）・時刻はすべて JST`;
  }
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

/** First character of a display name, used as an avatar initial. */
export function initialOf(name: string): string {
  return Array.from(name.trim())[0]?.toUpperCase() ?? "?";
}

/**
 * Only allow Discord channel links. Anything else (javascript:, lookalike
 * hosts, malformed values) collapses to "#" instead of reaching an href.
 */
/** Only allow avatar images served by Discord's CDN. */
export function safeAvatarUrl(url: string | null | undefined): string | null {
  if (url === null || url === undefined || url === "") {
    return null;
  }
  try {
    const parsed = new URL(url);
    if (
      parsed.protocol === "https:" &&
      parsed.username === "" &&
      parsed.password === "" &&
      (parsed.hostname === "cdn.discordapp.com" ||
        parsed.hostname === "media.discordapp.net")
    ) {
      return url;
    }
  } catch {
    // fall through to null
  }
  return null;
}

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

const NAV_ITEMS: ReadonlyArray<{
  key: ActivePage;
  href: string;
  label: string;
}> = [
  { key: "overview", href: "/", label: "概要" },
  { key: "announcements", href: "/announcements", label: "告知分析" },
  { key: "events", href: "/events", label: "イベント" },
  { key: "ranking", href: "/ranking", label: "ランキング" },
  { key: "daily", href: "/daily", label: "日別データ" },
];

export type AnnouncementSort = "newest" | "reactions";

const LANGUAGE_TABS: ReadonlyArray<{
  key: AnnouncementLanguage;
  label: string;
}> = [
  { key: "ja", label: "日本語" },
  { key: "en", label: "English" },
];

/** Render the Japanese/English tabs for the announcements and events pages. */
export function languageTabs(
  path: "/announcements" | "/events",
  selected: PeriodKey,
  sort: AnnouncementSort,
  language: AnnouncementLanguage,
) {
  return html`<nav class="sort-links" aria-label="言語">${LANGUAGE_TABS.map(
    (item) =>
      item.key === language
        ? html`<a href="${path}?days=${selected}&sort=${sort}&lang=${item.key}" class="active" aria-current="true">${item.label}</a>`
        : html`<a href="${path}?days=${selected}&sort=${sort}&lang=${item.key}">${item.label}</a>`,
  )}</nav>`;
}

/** Restore the saved color theme before first paint, and hide broken avatars. */
export const THEME_INIT_SCRIPT = html`<script>(function(){var theme="dark";try{var saved=localStorage.getItem("rga-theme");if(saved==="dark"||saved==="light"){theme=saved;}else if(window.matchMedia&&!window.matchMedia("(prefers-color-scheme: dark)").matches){theme="light";}}catch(e){theme="dark";}document.documentElement.setAttribute("data-theme",theme);document.addEventListener("error",function(e){var t=e.target;if(t&&t.tagName==="IMG"&&t.hasAttribute("data-avatar-img")){t.style.display="none";}},true);})();</script>`;

/** Toggle between light and dark themes and persist the choice. */
export const THEME_TOGGLE_SCRIPT = html`<script>(function(){var root=document.documentElement;var KEY="rga-theme";function sync(){var dark=root.getAttribute("data-theme")!=="light";var label=dark?"ライトモードに切り替え":"ダークモードに切り替え";document.querySelectorAll("[data-theme-toggle]").forEach(function(button){button.setAttribute("aria-label",label);button.setAttribute("title",label);});}document.querySelectorAll("[data-theme-toggle]").forEach(function(button){button.addEventListener("click",function(){var next=root.getAttribute("data-theme")==="light"?"dark":"light";root.setAttribute("data-theme",next);try{localStorage.setItem(KEY,next);}catch(e){}sync();});});sync();})();</script>`;

export function themeToggleButton(
  extraClass = "",
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const className = extraClass
    ? `theme-toggle ${extraClass}`
    : "theme-toggle";
  return html`<button class="${className}" type="button" data-theme-toggle aria-label="テーマを切り替え" title="テーマを切り替え"><svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"></path></svg><svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path></svg></button>`;
}

export const DOCUMENT_STYLES = html`<style>
:root {
  color-scheme: dark;
  --bg: #090b11;
  --bg-glow-1: rgba(99, 102, 241, 0.18);
  --bg-glow-2: rgba(34, 211, 238, 0.09);
  --header-bg: rgba(9, 11, 17, 0.78);
  --surface: #11141d;
  --surface-2: #161b27;
  --surface-hover: #1a2030;
  --surface-glass: rgba(17, 20, 29, 0.86);
  --border: #1f2635;
  --border-strong: #2d374b;
  --text: #eef2f8;
  --text-2: #c5cedd;
  --text-muted: #8b97ab;
  --text-faint: #657187;
  --accent: #818cf8;
  --accent-strong: #6366f1;
  --accent-hover: #a5b4fc;
  --accent-soft: rgba(129, 140, 248, 0.14);
  --accent-contrast: #0b1020;
  --cyan: #22d3ee;
  --pink: #f472b6;
  --amber: #fbbf24;
  --danger-bg: rgba(239, 68, 68, 0.12);
  --danger-border: rgba(248, 113, 113, 0.35);
  --danger-text: #fca5a5;
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.35);
  --shadow-lg: 0 24px 60px -24px rgba(0, 0, 0, 0.78);
  --bar: #3f4a8a;
  --bar-weekend: #7a3f6e;
  --bar-hot: #818cf8;
  --heat-blank-bg: #151a24;
  --heat-blank-fg: #5b6678;
  --heat-1-bg: #1b2340;
  --heat-1-fg: #a5b4fc;
  --heat-2-bg: #2c3b7a;
  --heat-2-fg: #dbe4ff;
  --heat-3-bg: #4f5fd6;
  --heat-3-fg: #ffffff;
  --heat-4-bg: #818cf8;
  --heat-4-fg: #0b1020;
  --rank-1-bg: rgba(251, 191, 36, 0.18);
  --rank-1-fg: #fcd34d;
  --rank-2-bg: rgba(203, 213, 225, 0.16);
  --rank-2-fg: #e2e8f0;
  --rank-3-bg: rgba(251, 146, 60, 0.16);
  --rank-3-fg: #fdba74;
  --body-accent-1: #818cf8;
  --body-accent-2: #22d3ee;
  --body-accent-3: #f472b6;
  --body-accent-4: #fbbf24;
  --focus: #a5b4fc;
  --discord: #5865f2;
}
:root[data-theme="light"] {
  color-scheme: light;
  --bg: #f4f6fb;
  --bg-glow-1: rgba(99, 102, 241, 0.1);
  --bg-glow-2: rgba(6, 182, 212, 0.08);
  --header-bg: rgba(255, 255, 255, 0.82);
  --surface: #ffffff;
  --surface-2: #f6f8fc;
  --surface-hover: #f1f5ff;
  --surface-glass: rgba(255, 255, 255, 0.9);
  --border: #e3e8f0;
  --border-strong: #cdd6e3;
  --text: #0f172a;
  --text-2: #3f4b61;
  --text-muted: #64748b;
  --text-faint: #94a3b8;
  --accent: #4f46e5;
  --accent-strong: #4f46e5;
  --accent-hover: #4338ca;
  --accent-soft: rgba(79, 70, 229, 0.09);
  --accent-contrast: #ffffff;
  --cyan: #0891b2;
  --pink: #db2777;
  --amber: #d97706;
  --danger-bg: #fef2f2;
  --danger-border: #fecaca;
  --danger-text: #b91c1c;
  --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
  --shadow-lg: 0 20px 50px -24px rgba(15, 23, 42, 0.22);
  --bar: #c7d2fe;
  --bar-weekend: #f9a8d4;
  --bar-hot: #4f46e5;
  --heat-blank-bg: #f1f5f9;
  --heat-blank-fg: #94a3b8;
  --heat-1-bg: #eef2ff;
  --heat-1-fg: #3730a3;
  --heat-2-bg: #c7d2fe;
  --heat-2-fg: #312e81;
  --heat-3-bg: #818cf8;
  --heat-3-fg: #ffffff;
  --heat-4-bg: #4f46e5;
  --heat-4-fg: #ffffff;
  --rank-1-bg: #fef3c7;
  --rank-1-fg: #b45309;
  --rank-2-bg: #f1f5f9;
  --rank-2-fg: #475569;
  --rank-3-bg: #ffedd5;
  --rank-3-fg: #9a3412;
  --body-accent-1: #6366f1;
  --body-accent-2: #0ea5e9;
  --body-accent-3: #ec4899;
  --body-accent-4: #f59e0b;
  --focus: #4f46e5;
  --discord: #5865f2;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "Noto Sans JP", "Yu Gothic UI", "Hiragino Kaku Gothic ProN", "Segoe UI", sans-serif;
  background-color: var(--bg);
  background-image:
    radial-gradient(900px 480px at 12% -8%, var(--bg-glow-1), transparent 62%),
    radial-gradient(820px 440px at 96% 2%, var(--bg-glow-2), transparent 58%);
  background-attachment: fixed;
  color: var(--text);
  font-size: 14px;
  line-height: 1.55;
  min-height: 100vh;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--accent); }
button { font-family: inherit; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; border-radius: 6px; }
.site-header {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  padding: 12px 24px;
  background: var(--header-bg);
  border-bottom: 1px solid var(--border);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-weight: 800;
  font-size: 15px;
  letter-spacing: -0.01em;
  color: var(--text);
  text-decoration: none;
  white-space: nowrap;
}
.brand:hover { color: var(--text); }
.brand-mark {
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6 50%, #22d3ee);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 800;
  box-shadow: 0 8px 22px -8px rgba(99, 102, 241, 0.7), inset 0 1px 0 rgba(255, 255, 255, 0.35);
}
.main-nav { display: flex; gap: 4px; flex-wrap: wrap; scrollbar-width: none; }
.main-nav::-webkit-scrollbar { display: none; }
.main-nav a {
  padding: 7px 12px;
  border-radius: 9px;
  color: var(--text-muted);
  text-decoration: none;
  font-size: 13px;
  font-weight: 600;
  transition: background 0.15s ease, color 0.15s ease;
}
.main-nav a:hover { background: var(--surface-2); color: var(--text); }
.main-nav a.active {
  background: var(--accent);
  color: var(--accent-contrast);
  box-shadow: 0 6px 18px -8px rgba(99, 102, 241, 0.7);
}
.header-user {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--text-muted);
}
.theme-toggle {
  width: 34px;
  height: 34px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}
.theme-toggle:hover { background: var(--surface-hover); color: var(--text); border-color: var(--border-strong); }
.theme-toggle svg { width: 17px; height: 17px; display: block; }
.theme-toggle .icon-sun { display: block; }
.theme-toggle .icon-moon { display: none; }
:root[data-theme="light"] .theme-toggle .icon-sun { display: none; }
:root[data-theme="light"] .theme-toggle .icon-moon { display: block; }
.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 4px 11px 4px 5px;
  border-radius: 999px;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  font-weight: 600;
}
.avatar {
  position: relative;
  width: 24px;
  height: 24px;
  flex: none;
  overflow: hidden;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--accent-strong), var(--cyan));
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 800;
  line-height: 1;
}
.avatar.has-image { background: var(--surface-2); border: 1px solid var(--border); }
.avatar-fallback { display: inline-flex; }
.avatar-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: inherit;
  display: block;
}
.user-suffix { color: var(--text-muted); font-weight: 500; }
.logout-form { margin: 0; display: inline-flex; }
.logout-link {
  padding: 7px 11px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-2);
  text-decoration: none;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}
.logout-link:hover { background: var(--surface-hover); color: var(--text); border-color: var(--border-strong); }
.page { max-width: 1200px; margin: 0 auto; padding: 28px 24px 56px; }
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
  margin-bottom: 22px;
}
.page-head h1 {
  margin: 0 0 6px;
  font-size: 26px;
  line-height: 1.2;
  letter-spacing: -0.025em;
  font-weight: 800;
  color: var(--text);
}
.page-head p { margin: 0; font-size: 12px; color: var(--text-muted); }
.periods, .sort-links {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex-wrap: wrap;
  padding: 3px;
  border-radius: 11px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.periods a, .sort-links a {
  padding: 6px 11px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  transition: background 0.15s ease, color 0.15s ease;
}
.periods a:hover, .sort-links a:hover { background: var(--surface-hover); color: var(--text); }
.periods a.active, .sort-links a.active {
  background: var(--accent);
  border-color: transparent;
  color: var(--accent-contrast);
  font-weight: 700;
  box-shadow: 0 4px 12px -6px rgba(99, 102, 241, 0.7);
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 18px;
  font-size: 12px;
  color: var(--text-muted);
}
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
.kpi, .panel, .ann-card, .day-card, .login-card {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 18px;
  box-shadow: var(--shadow-sm);
}
.kpi { position: relative; padding: 16px 18px; overflow: hidden; }
.kpi::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  background: var(--kpi-accent, var(--accent));
  opacity: 0.9;
}
.kpi:nth-child(1) { --kpi-accent: var(--body-accent-1); }
.kpi:nth-child(2) { --kpi-accent: var(--body-accent-2); }
.kpi:nth-child(3) { --kpi-accent: var(--body-accent-3); }
.kpi:nth-child(4) { --kpi-accent: var(--body-accent-4); }
.kpi .k-label {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  color: var(--text-muted);
  margin-bottom: 8px;
  font-weight: 700;
  letter-spacing: 0.01em;
}
.kpi .k-label::before {
  content: "";
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--kpi-accent);
}
.kpi .k-value {
  font-size: 29px;
  font-weight: 800;
  color: var(--text);
  line-height: 1.1;
  letter-spacing: -0.035em;
  font-variant-numeric: tabular-nums;
}
.kpi .k-value small { font-size: 12px; font-weight: 600; color: var(--text-muted); margin-left: 4px; letter-spacing: 0; }
.kpi .k-value-slot { font-size: 21px; letter-spacing: -0.02em; }
.kpi .k-sub { font-size: 11px; color: var(--text-muted); margin-top: 8px; line-height: 1.5; }
.grid { display: grid; grid-template-columns: 1.55fr 1fr; gap: 14px; margin-bottom: 14px; }
.grid-even { display: grid; grid-template-columns: 1fr 1.15fr; gap: 14px; margin-bottom: 14px; }
.panel { padding: 20px; min-width: 0; }
.panel h2 { margin: 0 0 4px; font-size: 15px; font-weight: 700; letter-spacing: -0.01em; color: var(--text); }
.panel .p-sub { font-size: 11px; color: var(--text-muted); margin: 0 0 14px; }
.more-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 14px;
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
  text-decoration: none;
  transition: color 0.15s ease, gap 0.15s ease;
}
.more-link:hover { color: var(--accent-hover); gap: 7px; }
.chart-scroll { overflow-x: auto; overflow-y: hidden; padding-bottom: 2px; }
.chart { display: flex; align-items: flex-end; gap: 4px; height: 180px; padding-top: 16px; border-bottom: 1px solid var(--border); }
.bar-wrap { flex: 1 0 4px; min-width: 4px; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; height: 100%; position: relative; }
.bar { width: 100%; max-width: 20px; border-radius: 5px 5px 2px 2px; background: var(--bar); transition: height 0.25s ease, filter 0.15s ease; }
.bar:hover { filter: brightness(1.15); }
.bar.weekend { background: var(--bar-weekend); }
.bar.hot { background: var(--bar-hot); }
.chart-axis { display: flex; justify-content: space-between; font-size: 10px; color: var(--text-faint); margin-top: 6px; font-variant-numeric: tabular-nums; }
.legend { display: flex; gap: 14px; flex-wrap: wrap; font-size: 11px; color: var(--text-muted); margin-top: 12px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; background: var(--bar); }
.legend i.weekend { background: var(--bar-weekend); }
.empty {
  font-size: 12px;
  color: var(--text-muted);
  background: var(--surface-2);
  border: 1px dashed var(--border-strong);
  border-radius: 12px;
  padding: 20px;
  margin: 0;
  text-align: center;
}
.table-wrap { overflow-x: auto; margin: 0 -2px; }
table.data { width: 100%; border-collapse: collapse; font-size: 12px; }
table.data th {
  text-align: left;
  font-size: 10px;
  letter-spacing: 0.04em;
  color: var(--text-faint);
  font-weight: 700;
  padding: 0 8px 8px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
table.data td { padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; color: var(--text-2); }
table.data tbody tr { transition: background 0.12s ease; }
table.data tbody tr:hover { background: var(--surface-2); }
table.data tr:last-child td { border-bottom: none; }
.nowrap { white-space: nowrap; }
.user { display: flex; align-items: center; gap: 9px; font-weight: 600; color: var(--text); min-width: 0; }
.user .avatar { width: 28px; height: 28px; font-size: 11px; box-shadow: 0 0 0 1px var(--border); }
.rate { font-weight: 800; color: var(--text); font-variant-numeric: tabular-nums; }
table.data tbody td:first-child .rate {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 24px;
  border-radius: 8px;
  background: var(--surface-2);
  font-size: 11px;
}
table.data tbody tr:nth-child(1) td:first-child .rate { background: var(--rank-1-bg); color: var(--rank-1-fg); }
table.data tbody tr:nth-child(2) td:first-child .rate { background: var(--rank-2-bg); color: var(--rank-2-fg); }
table.data tbody tr:nth-child(3) td:first-child .rate { background: var(--rank-3-bg); color: var(--rank-3-fg); }
.bar-mini { height: 6px; width: 100px; max-width: 100%; border-radius: 999px; background: var(--surface-2); margin-top: 6px; overflow: hidden; border: 1px solid var(--border); }
.bar-mini i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent-strong), var(--cyan)); border-radius: 999px; }
.ann-title { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-2); }
.muted { color: var(--text-muted); font-size: 11px; }
.heat { width: 100%; border-collapse: separate; border-spacing: 4px; font-size: 10px; color: var(--text-muted); table-layout: fixed; }
.heat th { font-weight: 600; text-align: center; padding-bottom: 2px; white-space: nowrap; color: var(--text-muted); }
.heat th[scope="row"] { text-align: left; padding-left: 2px; width: 24px; color: var(--text-2); }
.heat td { height: 32px; border-radius: 8px; text-align: center; font-weight: 700; font-size: 10px; font-variant-numeric: tabular-nums; transition: transform 0.12s ease; }
.heat td:hover { transform: scale(1.04); }
.heat td.blank { background: var(--heat-blank-bg); color: var(--heat-blank-fg); }
.heat td.h1 { background: var(--heat-1-bg); color: var(--heat-1-fg); }
.heat td.h2 { background: var(--heat-2-bg); color: var(--heat-2-fg); }
.heat td.h3 { background: var(--heat-3-bg); color: var(--heat-3-fg); }
.heat td.h4 { background: var(--heat-4-bg); color: var(--heat-4-fg); }
.ann-list { display: flex; flex-direction: column; gap: 14px; }
.ann-card { position: relative; padding: 18px 20px; overflow: hidden; }
.ann-card::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  background: linear-gradient(180deg, var(--accent-strong), var(--cyan));
  opacity: 0.7;
}
.ann-card-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: var(--text-muted); margin-bottom: 10px; }
.ann-card-head time { font-weight: 700; color: var(--text); font-variant-numeric: tabular-nums; }
.ann-card-head .author { font-weight: 600; color: var(--text-2); }
.discord-link {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  text-decoration: none;
  white-space: nowrap;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.discord-link:hover { background: var(--accent-soft); border-color: var(--border-strong); }
.ann-excerpt { margin: 0 0 14px; font-size: 14px; line-height: 1.8; color: var(--text); white-space: pre-wrap; overflow-wrap: anywhere; }
.ann-stats { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: var(--text-muted); margin-bottom: 10px; }
.ann-stats strong { color: var(--text); font-size: 15px; font-weight: 800; font-variant-numeric: tabular-nums; margin-left: 2px; }
.reaction-list { display: flex; flex-wrap: wrap; gap: 6px; list-style: none; margin: 0; padding: 0; }
.reaction-list li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-2);
  font-variant-numeric: tabular-nums;
}
.reaction-list .emoji { font-size: 13px; }
.day-list { display: flex; flex-direction: column; gap: 12px; }
.day-card { padding: 18px 20px; }
.day-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
.day-head h2 { margin: 0; font-size: 16px; color: var(--text); font-variant-numeric: tabular-nums; }
.day-stats { display: flex; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--text-muted); }
.day-stats span { padding: 4px 9px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); font-variant-numeric: tabular-nums; }
.day-announcements { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.day-announcements li {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--surface-2);
  border: 1px solid transparent;
  font-size: 13px;
  color: var(--text);
}
.day-excerpt { overflow-wrap: anywhere; }
.ann-reactions { flex: none; font-size: 11px; color: var(--accent); font-weight: 700; white-space: nowrap; }
.day-empty { margin: 0; font-size: 12px; color: var(--text-faint); }
.login-wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; position: relative; overflow: hidden; }
.login-wrap::before {
  content: "";
  position: absolute;
  width: 520px;
  height: 520px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--bg-glow-1), transparent 65%);
  top: -170px;
  left: 50%;
  transform: translateX(-80%);
  pointer-events: none;
}
.login-theme-toggle { position: fixed; top: 18px; right: 18px; z-index: 5; }
.login-card {
  position: relative;
  width: 100%;
  max-width: 410px;
  padding: 32px 30px;
  text-align: center;
  box-shadow: var(--shadow-lg);
  background: var(--surface-glass);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
}
.login-card .brand-mark { width: 52px; height: 52px; margin: 0 auto 16px; font-size: 22px; border-radius: 15px; }
.login-card h1 { margin: 0 0 8px; font-size: 20px; letter-spacing: -0.02em; color: var(--text); }
.login-card .lead { margin: 0 0 22px; font-size: 12px; color: var(--text-muted); line-height: 1.8; }
.login-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  padding: 12px 18px;
  border-radius: 12px;
  background: linear-gradient(180deg, #6671f5, var(--discord));
  color: #fff;
  font-weight: 700;
  text-decoration: none;
  box-shadow: 0 10px 24px -12px rgba(88, 101, 242, 0.85);
  transition: transform 0.12s ease, filter 0.15s ease;
}
.login-button:hover { filter: brightness(1.06); transform: translateY(-1px); }
.login-error {
  margin: 0 0 16px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--danger-bg);
  border: 1px solid var(--danger-border);
  color: var(--danger-text);
  font-size: 12px;
  text-align: left;
  overflow-wrap: anywhere;
}
.foot-note { font-size: 11px; color: var(--text-faint); margin-top: 18px; text-align: right; line-height: 1.7; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; animation: none !important; scroll-behavior: auto !important; }
}
@media (max-width: 820px) {
  .site-header { padding: 12px 16px; gap: 10px; }
  .main-nav { order: 3; width: 100%; overflow-x: auto; flex-wrap: nowrap; padding-bottom: 2px; }
  .main-nav a { white-space: nowrap; }
  .page { padding: 20px 14px 44px; }
  .page-head { align-items: flex-start; flex-direction: column; gap: 12px; }
  .page-head h1 { font-size: 22px; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid, .grid-even { grid-template-columns: 1fr; }
  .ann-title { max-width: 180px; }
  .discord-link { margin-left: 0; }
  .panel { padding: 16px; }
}
@media (max-width: 520px) {
  .kpis { grid-template-columns: 1fr; }
  .toolbar { gap: 8px; }
  .heat td { height: 28px; }
  .foot-note { text-align: left; }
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
<meta name="color-scheme" content="dark light">
<title>${title} | RGA 運営ダッシュボード</title>
${THEME_INIT_SCRIPT}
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
    ${themeToggleButton()}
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
${THEME_TOGGLE_SCRIPT}
</body>
</html>`;
}
