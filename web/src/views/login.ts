import { html } from "hono/html";
import type { HtmlEscapedString } from "hono/utils/html";

import {
  DOCUMENT_STYLES,
  THEME_INIT_SCRIPT,
  THEME_TOGGLE_SCRIPT,
  themeToggleButton,
} from "./layout.js";

export function renderLoginPage(
  errorMessage?: string,
): HtmlEscapedString | Promise<HtmlEscapedString> {
  return html`<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>ログイン | RGA 運営ダッシュボード</title>
${THEME_INIT_SCRIPT}
${DOCUMENT_STYLES}
</head>
<body>
${themeToggleButton("login-theme-toggle")}
<main class="login-wrap">
  <section class="login-card">
    <div class="brand-mark" aria-hidden="true">R</div>
    <h1>RGA 運営ダッシュボード</h1>
    <p class="lead">Discord アカウントでログインすると、学園の活動状況や告知の反応を確認できます。</p>
    ${errorMessage !== undefined && errorMessage !== ""
      ? html`<p class="login-error" role="alert">${errorMessage}</p>`
      : ""}
    <a class="login-button" href="/auth/login">Discord でログイン</a>
  </section>
</main>
${THEME_TOGGLE_SCRIPT}
</body>
</html>`;
}
