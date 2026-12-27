import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import { formatNumber, jstDateTime, type PeriodKey } from "../analytics.js";
import type { DailyPoint, OverviewData } from "../types.js";
import {
  BUCKET_LABELS,
  PERIOD_LABELS,
  WEEKDAY_LABELS,
  bucketLabel,
  formatAverage,
  formatDateLabel,
  formatShortDate,
  pageLayout,
  periodLabel,
  rangeSubtitle,
} from "./layout.js";
import { renderRankingTable } from "./ranking.js";

const OVERVIEW_RANKING_LIMIT = 10;
const OVERVIEW_LATEST_LIMIT = 5;

function isWeekend(date: string): boolean {
  const [year, month, day] = date.split("-").map(Number);
  const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
  return weekday === 0 || weekday === 6;
}

function heatLevel(average: number, maxAverage: number): string {
  if (maxAverage <= 0) {
    return "h1";
  }
  const ratio = average / maxAverage;
  if (ratio > 0.75) {
    return "h4";
  }
  if (ratio > 0.5) {
    return "h3";
  }
  if (ratio > 0.25) {
    return "h2";
  }
  return "h1";
}

function renderDailyChart(daily: readonly DailyPoint[]) {
  if (daily.length === 0) {
    return html`<p class="empty">日別データはまだありません</p>`;
  }
  const maxCount = daily.reduce(
    (max, point) => Math.max(max, point.messageCount),
    0,
  );
  const bars = daily.map((point) => {
    const height =
      maxCount > 0 ? Math.round((point.messageCount / maxCount) * 100) : 0;
    const classes = ["bar"];
    if (isWeekend(point.date)) {
      classes.push("weekend");
    }
    if (maxCount > 0 && point.messageCount === maxCount) {
      classes.push("hot");
    }
    const title = `${formatDateLabel(point.date)} メッセージ ${formatNumber(point.messageCount)}件・発言者 ${formatNumber(point.activeUsers)}人`;
    return html`<div class="bar-wrap" title="${title}"><div class="${classes.join(
      " ",
    )}" style="height:${height}%"></div></div>`;
  });
  const axis =
    daily.length > 2
      ? [
          daily[0],
          daily[Math.floor((daily.length - 1) / 2)],
          daily[daily.length - 1],
        ]
      : daily;
  const minWidth = `${daily.length * 8}px`;
  return html`<div class="chart-scroll">
<div class="chart" role="img" aria-label="日別のメッセージ数の推移" style="min-width:${minWidth}">${bars}</div>
<div class="chart-axis" style="min-width:${minWidth}">${axis.map(
    (point) => html`<span>${formatShortDate(point.date)}</span>`,
  )}</div>
</div>
<div class="legend">
  <span><i></i>平日</span>
  <span><i class="weekend"></i>土日</span>
</div>`;
}

function renderHeatmap(data: OverviewData) {
  const maxAverage = data.heatmap.reduce(
    (max, row) =>
      row.reduce(
        (rowMax, cell) =>
          cell.average !== null && cell.average > rowMax
            ? cell.average
            : rowMax,
        max,
      ),
    0,
  );
  const rows = WEEKDAY_LABELS.map((weekdayLabel, weekday) => {
    const cells = BUCKET_LABELS.map((_, bucket) => {
      const cell = data.heatmap[weekday]?.[bucket];
      if (!cell || cell.average === null || cell.count <= 0) {
        return html`<td class="blank">—</td>`;
      }
      const title = `${weekdayLabel}曜 ${bucketLabel(bucket)} 1日あたり平均 ${formatAverage(cell.average)}件（${cell.count}日分）`;
      return html`<td class="${heatLevel(cell.average, maxAverage)}" title="${title}">${formatAverage(cell.average)}</td>`;
    });
    return html`<tr><th scope="row">${weekdayLabel}</th>${cells}</tr>`;
  });
  return html`<table class="heat" aria-label="活動量ヒートマップ">
<thead><tr><th></th>${BUCKET_LABELS.map(
    (label) => html`<th scope="col">${label}</th>`,
  )}</tr></thead>
<tbody>${rows}</tbody>
</table>
<div class="legend">
  <span>色が濃いほどメッセージ数が多い</span>
  <span>— はデータなし</span>
  <span>1日あたり平均メッセージ数を表示</span>
</div>`;
}

function renderLatestAnnouncements(data: OverviewData) {
  const latest = data.latestAnnouncements.slice(0, OVERVIEW_LATEST_LIMIT);
  if (latest.length === 0) {
    return html`<p class="empty">告知はまだありません</p>`;
  }
  return html`<div class="table-wrap"><table class="data">
<thead><tr><th>投稿日時</th><th>内容</th></tr></thead>
<tbody>${latest.map((item) => {
    const dt = jstDateTime(item.postedAt);
    return html`<tr>
<td class="nowrap"><time datetime="${item.postedAt}">${dt.label}</time></td>
<td><div class="ann-title" title="${item.excerpt}">${item.excerpt}</div></td>
</tr>`;
  })}</tbody>
</table></div>`;
}

export function renderOverviewPage(
  data: OverviewData,
  selected: PeriodKey,
  userName: string | null,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  const periodLinks = PERIOD_LABELS.map(({ key, label }) =>
    key === selected
      ? html`<a href="/?days=${key}" class="active" aria-current="true">${label}</a>`
      : html`<a href="/?days=${key}">${label}</a>`,
  );

  const bestSlot = data.bestSlot;
  const weekdayLabel =
    bestSlot !== null ? WEEKDAY_LABELS[bestSlot.weekday] : undefined;
  const bestSlotText =
    bestSlot === null || weekdayLabel === undefined
      ? "—"
      : `${weekdayLabel}曜 ${bucketLabel(bestSlot.bucket)}`;
  const bestSlotSub =
    bestSlot === null || bestSlot.average === null
      ? "データがまだありません"
      : `1日あたり平均 ${formatAverage(bestSlot.average)}件`;

  const topDayText =
    data.topDay === null
      ? ""
      : `・最多 ${formatDateLabel(data.topDay.date)}（${formatNumber(data.topDay.messageCount)}件）`;
  const averagePerDayText =
    data.averageMessagesPerDay === null
      ? "—"
      : `${formatAverage(data.averageMessagesPerDay)}`;

  return pageLayout(
    "概要",
    "overview",
    html`<div class="page-head">
  <div>
    <h1>学園の活動状況</h1>
    <p>${rangeSubtitle(data.range, selected)}</p>
  </div>
  <nav class="periods" aria-label="集計期間">${periodLinks}</nav>
</div>

<div class="kpis">
  <div class="kpi">
    <div class="k-label">メッセージ数（${periodLabel(selected)}）</div>
    <div class="k-value">${formatNumber(data.messageCount)}<small>件</small></div>
    <div class="k-sub">投稿ベースの合計${topDayText}</div>
  </div>
  <div class="kpi">
    <div class="k-label">発言者数</div>
    <div class="k-value">${formatNumber(data.activeUsers)}<small>人</small></div>
    <div class="k-sub">期間内に1回以上発言した人</div>
  </div>
  <div class="kpi">
    <div class="k-label">1日平均メッセージ数</div>
    <div class="k-value">${
      data.averageMessagesPerDay === null
        ? "—"
        : html`${averagePerDayText}<small>件</small>`
    }</div>
    <div class="k-sub">${formatNumber(data.daily.length)}日分の平均</div>
  </div>
  <div class="kpi">
    <div class="k-label">活発な時間帯</div>
    <div class="k-value k-value-slot">${bestSlotText}</div>
    <div class="k-sub">${bestSlotSub}</div>
  </div>
</div>

<div class="grid">
  <section class="panel">
    <h2>日別の活動量</h2>
    <p class="p-sub">棒 = メッセージ数（対象ギルド全体・Bot/Webhook を除く）</p>
    ${renderDailyChart(data.daily)}
  </section>
  <section class="panel">
    <h2>活動量ヒートマップ</h2>
    <p class="p-sub">曜日 × 時間帯ごとの1日あたり平均メッセージ数（選択期間）</p>
    ${renderHeatmap(data)}
  </section>
</div>

<div class="grid-even">
  <section class="panel">
    <h2>発言数ランキング</h2>
    <p class="p-sub">期間内の発言数トップ（${formatNumber(data.ranking.length)}人表示）</p>
    ${renderRankingTable(data.ranking.slice(0, OVERVIEW_RANKING_LIMIT))}
    <a class="more-link" href="/ranking?days=${selected}">ランキングをすべて見る →</a>
  </section>
  <section class="panel">
    <h2>告知一覧</h2>
    <p class="p-sub">アナウンスチャンネルの投稿（新しい順）</p>
    ${renderLatestAnnouncements(data)}
    <a class="more-link" href="/announcements">告知分析をすべて見る →</a>
  </section>
</div>

<div class="foot-note">集計期間: ${formatDateLabel(data.range.endDate)} 時点・時刻はすべて JST</div>`,
    userName,
  );
}
