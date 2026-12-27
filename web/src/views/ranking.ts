import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber, type PeriodKey } from "../analytics.js";
import type { RankingData, RankingItem } from "../types.js";
import {
  PERIOD_LABELS,
  initialOf,
  pageLayout,
  rangeSubtitle,
  safeAvatarUrl,
} from "./layout.js";

function renderRankingAvatar(item: RankingItem) {
  const initial = initialOf(item.displayName);
  const avatarUrl = safeAvatarUrl(item.avatarUrl);
  if (avatarUrl === null) {
    return html`<span class="avatar" aria-hidden="true">${initial}</span>`;
  }
  return html`<span class="avatar has-image" aria-hidden="true"><span class="avatar-fallback">${initial}</span><img class="avatar-img" data-avatar-img src="${avatarUrl}" alt="" width="28" height="28" loading="lazy" decoding="async" referrerpolicy="no-referrer"></span>`;
}

/** Render a message-count ranking table. */
export function renderRankingTable(
  ranking: readonly RankingItem[],
  emptyMessage = "発言データがまだありません",
): HtmlEscapedString | Promise<HtmlEscapedString> {
  if (ranking.length === 0) {
    return html`<p class="empty">${emptyMessage}</p>`;
  }
  const maxCount = ranking.reduce(
    (max, item) => Math.max(max, item.messageCount),
    1,
  );
  return html`<div class="table-wrap"><table class="data">
<thead><tr><th>順位</th><th>学生</th><th>発言数</th><th>発言日数</th></tr></thead>
<tbody>${ranking.map(
    (item, index) => html`<tr>
<td class="nowrap"><span class="rate">${index + 1}</span></td>
<td><div class="user">${renderRankingAvatar(item)}<span>${item.displayName}</span></div></td>
<td><span class="rate">${formatNumber(item.messageCount)}</span>件<div class="bar-mini"><i style="width:${Math.max(
      0,
      Math.min(100, Math.round((item.messageCount / maxCount) * 100)),
    )}%"></i></div></td>
<td class="nowrap">${formatNumber(item.activeDays)}日</td>
</tr>`,
  )}</tbody>
</table></div>`;
}

export function renderRankingPage(
  data: RankingData,
  selected: PeriodKey,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    key === selected
      ? html`<a href="/ranking?days=${key}" class="active" aria-current="true">${label}</a>`
      : html`<a href="/ranking?days=${key}">${label}</a>`,
  );

  return pageLayout(
    "発言数ランキング",
    "ranking",
    html`<div class="page-head">
  <div>
    <h1>発言数ランキング</h1>
    <p>${rangeSubtitle(data.range, selected)}</p>
  </div>
  <nav class="periods" aria-label="集計期間">${periodLinks}</nav>
</div>
<section class="panel">
  <h2>期間内の発言数ランキング</h2>
  <p class="p-sub">対象期間に発言した ${formatNumber(data.ranking.length)}人を発言数の多い順に表示しています。</p>
  ${renderRankingTable(data.ranking)}
</section>
<div class="foot-note">発言数は対象ギルドのメッセージ数（Bot・Webhook を除く）・時刻はすべて JST</div>`,
  );
}
