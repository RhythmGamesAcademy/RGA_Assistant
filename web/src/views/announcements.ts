import { html, raw } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import {
  formatNumber,
  jstDateTime,
  type AnnouncementLanguageFilter,
  type PeriodKey,
} from "../analytics.js";
import type { AnnouncementItem, AnnouncementsData } from "../types.js";
import {
  PERIOD_LABELS,
  pageLayout,
  rangeSubtitle,
  safeDiscordUrl,
} from "./layout.js";

type SortKey = "newest" | "reactions";

const LANGUAGE_OPTIONS: {
  key: AnnouncementLanguageFilter;
  label: string;
}[] = [
  { key: "all", label: "すべて" },
  { key: "ja", label: "日本語" },
  { key: "en", label: "英語" },
];

function announcementsHref(
  period: PeriodKey,
  sort: SortKey,
  language: AnnouncementLanguageFilter,
): string {
  const params = new URLSearchParams({ days: period, sort });
  if (language !== "all") {
    params.set("lang", language);
  }
  return `/announcements?${params.toString()}`;
}

function filterLink(href: string, active: boolean, label: string) {
  // href is built only from validated period/sort/language values.
  const safeHref = raw(href);
  return active
    ? html`<a href="${safeHref}" class="active" aria-current="true">${label}</a>`
    : html`<a href="${safeHref}">${label}</a>`;
}

function renderAnnouncementCard(item: AnnouncementItem) {
  const dt = jstDateTime(item.postedAt);
  return html`<article class="ann-card">
  <div class="ann-card-head">
    <time datetime="${item.postedAt}">${dt.label}</time>
    <span class="author">${item.authorName}</span>
    <a class="discord-link" href="${safeDiscordUrl(item.url)}" target="_blank" rel="noopener noreferrer">Discord で開く ↗</a>
  </div>
  <p class="ann-excerpt">${item.excerpt}</p>
  <div class="ann-stats">
    <span>リアクション <strong>${formatNumber(item.reactionCount)}</strong></span>
    <span>ユニーク <strong>${formatNumber(item.uniqueReactors)}人</strong></span>
  </div>
  ${
    item.reactions.length > 0
      ? html`<ul class="reaction-list" aria-label="絵文字ごとのリアクション">${item.reactions.map(
          (reaction) =>
            html`<li><span class="emoji">${reaction.emoji}</span><span>${formatNumber(reaction.count)}</span></li>`,
        )}</ul>`
      : ""
  }
</article>`;
}

export function renderAnnouncementsPage(
  data: AnnouncementsData,
  selected: PeriodKey,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    filterLink(
      announcementsHref(key, data.sort, data.language),
      key === selected,
      label,
    ),
  );
  const sortLinks = (
    [
      { key: "newest", label: "新着順" },
      { key: "reactions", label: "リアクション順" },
    ] as const
  ).map(({ key, label }) =>
    filterLink(
      announcementsHref(selected, key, data.language),
      key === data.sort,
      label,
    ),
  );
  const languageLinks = LANGUAGE_OPTIONS.map(({ key, label }) =>
    filterLink(
      announcementsHref(selected, data.sort, key),
      key === data.language,
      label,
    ),
  );

  return pageLayout(
    "告知分析",
    "announcements",
    html`<div class="page-head">
  <div>
    <h1>告知分析</h1>
    <p>${rangeSubtitle(data.range, selected)}</p>
  </div>
  <nav class="periods" aria-label="集計期間">${periodLinks}</nav>
</div>

<div class="toolbar">
  <nav class="sort-links" aria-label="並び替え">
    ${sortLinks}
  </nav>
  <nav class="sort-links lang-links" aria-label="言語で絞り込み">
    ${languageLinks}
  </nav>
  <span>${formatNumber(data.announcements.length)}件表示（最大100件）</span>
</div>

${
  data.announcements.length === 0
    ? html`<p class="empty">${data.language === "all" ? "告知はまだありません" : "該当する告知はありません"}</p>`
    : html`<div class="ann-list">${data.announcements.map(renderAnnouncementCard)}</div>`
}
<div class="foot-note">リアクションは人間のユーザーのみ集計（Bot・Webhook を除く）・時刻はすべて JST</div>`,
  );
}
