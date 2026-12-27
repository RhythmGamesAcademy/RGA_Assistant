import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber } from "../analytics.js";
import type { RegularItem, RegularsData } from "../types.js";
import {
  activeDaysPercent,
  formatIntervalDays,
  initialOf,
  pageLayout,
} from "./layout.js";

export function renderRegularTable(
  regulars: readonly RegularItem[],
): HtmlEscapedString | Promise<HtmlEscapedString> {
  if (regulars.length === 0) {
    return html`<p class="empty">常連はまだいません</p>`;
  }
  return html`<div class="table-wrap"><table class="data">
<thead><tr><th>学生</th><th>発言日数</th><th>発言数</th><th>平均間隔</th></tr></thead>
<tbody>${regulars.map(
    (item) => html`<tr>
<td><div class="user"><span class="avatar" aria-hidden="true">${initialOf(item.displayName)}</span><span>${item.displayName}</span></div></td>
<td><span class="rate">${item.activeDays} / 30日</span><div class="bar-mini"><i style="width:${activeDaysPercent(item.activeDays)}%"></i></div></td>
<td>${formatNumber(item.messageCount)}</td>
<td>${formatIntervalDays(item.averageIntervalDays)}</td>
</tr>`,
  )}</tbody>
</table></div>`;
}

export function renderRegularsPage(
  data: RegularsData,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  return pageLayout(
    "常連",
    "regulars",
    html`<div class="page-head">
  <div>
    <h1>常連</h1>
    <p>直近30日で10日以上発言した人（${formatNumber(data.regularCount)}人）・時刻はすべて JST</p>
  </div>
</div>
<section class="panel">
  <h2>常連一覧</h2>
  <p class="p-sub">基準: 直近30日で10日以上発言した人。平均間隔は 30 ÷ 発言日数（小数第1位）の目安です。</p>
  ${renderRegularTable(data.regulars)}
</section>`,
  );
}
