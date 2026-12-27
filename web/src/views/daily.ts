import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber, type PeriodKey } from "../analytics.js";
import type { DailyData } from "../types.js";
import {
  PERIOD_LABELS,
  formatDateLabel,
  pageLayout,
  rangeSubtitle,
} from "./layout.js";

export function renderDailyPage(
  data: DailyData,
  selected: PeriodKey,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    key === selected
      ? html`<a href="/daily?days=${key}" class="active" aria-current="true">${label}</a>`
      : html`<a href="/daily?days=${key}">${label}</a>`,
  );

  const dayCards = data.days.map((day) => {
    const announcements = data.announcementsByDate[day.date] ?? [];
    return html`<article class="day-card">
  <div class="day-head">
    <h2><time datetime="${day.date}">${formatDateLabel(day.date)}</time></h2>
    <div class="day-stats">
      <span>メッセージ ${formatNumber(day.messageCount)}件</span>
      <span>発言者 ${formatNumber(day.activeUsers)}人</span>
    </div>
  </div>
  ${announcements.length === 0
    ? html`<p class="day-empty">この日の告知はありません</p>`
    : html`<ul class="day-announcements">${announcements.map(
        (item) =>
          html`<li data-message-id="${item.messageId}"><span class="day-excerpt">${item.excerpt}</span><span class="ann-reactions">リアクションした人数 ${formatNumber(item.uniqueReactors)}人</span></li>`,
      )}</ul>`}
</article>`;
  });

  return pageLayout(
    "日別データ",
    "daily",
    html`<div class="page-head">
  <div>
    <h1>日別データ</h1>
    <p>${rangeSubtitle(data.range, selected)}</p>
  </div>
  <nav class="periods" aria-label="集計期間">${periodLinks}</nav>
</div>
${data.days.length === 0
  ? html`<p class="empty">日別データはまだありません</p>`
  : html`<div class="day-list">${dayCards}</div>`}
<div class="foot-note">日付・時刻はすべて日本時間（JST）です</div>`,
  );
}
