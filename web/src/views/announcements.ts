import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber, jstDateTime, type PeriodKey } from "../analytics.js";
import type { AnnouncementItem, AnnouncementsData } from "../types.js";
import { languageTabs } from "./layout.js";
import {
  PERIOD_LABELS,
  pageLayout,
  rangeSubtitle,
  safeDiscordUrl,
} from "./layout.js";

type SortKey = "newest" | "reactions";

export function renderAnnouncementCard(item: AnnouncementItem) {
  const dt = jstDateTime(item.postedAt);
  return html`<article class="ann-card">
  <div class="ann-card-head">
    <time datetime="${item.postedAt}">${dt.label}</time>
    <span class="author">${item.authorName}</span>
    <a class="discord-link" href="${safeDiscordUrl(item.url)}" target="_blank" rel="noopener noreferrer">Discord で開く ↗</a>
  </div>
  <p class="ann-excerpt">${item.excerpt}</p>
  <div class="ann-stats">
    <span>リアクションした人数 <strong>${formatNumber(item.uniqueReactors)}人</strong></span>
    <span>リアクション合計 <strong>${formatNumber(item.reactionCount)}</strong>件</span>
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

function sortLink(
  selected: PeriodKey,
  sort: SortKey,
  current: SortKey,
  label: string,
  language: "ja" | "en",
) {
  return sort === current
    ? html`<a href="/announcements?days=${selected}&sort=${sort}&lang=${language}" class="active" aria-current="true">${label}</a>`
    : html`<a href="/announcements?days=${selected}&sort=${sort}&lang=${language}">${label}</a>`;
}

export function renderAnnouncementsPage(
  data: AnnouncementsData,
  selected: PeriodKey,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const language = data.language;
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    key === selected
      ? html`<a href="/announcements?days=${key}&sort=${data.sort}&lang=${language}" class="active" aria-current="true">${label}</a>`
      : html`<a href="/announcements?days=${key}&sort=${data.sort}&lang=${language}">${label}</a>`,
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
  ${languageTabs("/announcements", selected, data.sort, language)}
  <nav class="sort-links" aria-label="並び替え">
    ${sortLink(selected, "newest", data.sort, "新着順", language)}
    ${sortLink(selected, "reactions", data.sort, "リアクション順", language)}
  </nav>
  <span>${formatNumber(data.announcements.length)}件表示（最大100件）</span>
</div>

${
  data.announcements.length === 0
    ? html`<p class="empty">${language === "en" ? "英語の告知はまだありません" : "告知はまだありません"}</p>`
    : html`<div class="ann-list">${data.announcements.map(renderAnnouncementCard)}</div>`
}
<div class="foot-note">1時間以内の連続投稿は同じ告知としてリアクションを合算しています・リアクションは人間のユーザーのみ集計（Bot・Webhook を除く）・時刻はすべて JST</div>`,
  );
}
