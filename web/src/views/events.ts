import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber, type PeriodKey } from "../analytics.js";
import type { EventsData } from "../types.js";
import { renderAnnouncementCard } from "./announcements.js";
import { languageTabs } from "./layout.js";
import {
  PERIOD_LABELS,
  pageLayout,
  rangeSubtitle,
} from "./layout.js";

type SortKey = "newest" | "reactions";

function sortLink(
  selected: PeriodKey,
  sort: SortKey,
  current: SortKey,
  label: string,
  language: "ja" | "en",
) {
  return sort === current
    ? html`<a href="/events?days=${selected}&sort=${sort}&lang=${language}" class="active" aria-current="true">${label}</a>`
    : html`<a href="/events?days=${selected}&sort=${sort}&lang=${language}">${label}</a>`;
}

export function renderEventsPage(
  data: EventsData,
  selected: PeriodKey,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const language = data.language;
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    key === selected
      ? html`<a href="/events?days=${key}&sort=${data.sort}&lang=${language}" class="active" aria-current="true">${label}</a>`
      : html`<a href="/events?days=${key}&sort=${data.sort}&lang=${language}">${label}</a>`,
  );

  return pageLayout(
    "イベント告知",
    "events",
    html`<div class="page-head">
  <div>
    <h1>イベント告知</h1>
    <p>${rangeSubtitle(data.range, selected)}</p>
  </div>
  <nav class="periods" aria-label="集計期間">${periodLinks}</nav>
</div>

<div class="toolbar">
  ${languageTabs("/events", selected, data.sort, language)}
  <nav class="sort-links" aria-label="並び替え">
    ${sortLink(selected, "newest", data.sort, "新着順", language)}
    ${sortLink(selected, "reactions", data.sort, "リアクション順", language)}
  </nav>
  <span>${formatNumber(data.events.length)}件表示（最大100件）</span>
</div>

${
  data.events.length === 0
    ? html`<p class="empty">${language === "en" ? "英語のイベント告知はまだありません" : "イベント告知はまだありません"}</p>`
    : html`<div class="ann-list">${data.events.map(renderAnnouncementCard)}</div>`
}
<div class="foot-note">イベント告知は通常の告知集計とは別枠です・1時間以内の連続投稿は同じ告知としてリアクションを合算しています・リアクションは人間のユーザーのみ集計（Bot・Webhook を除く）・時刻はすべて JST</div>`,
  );
}
