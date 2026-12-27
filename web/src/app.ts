import { Hono } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";

import { parseLanguage, parsePeriod, resolveRange } from "./analytics.js";
import {
  SESSION_COOKIE,
  STATE_COOKIE,
  buildAuthorizeUrl,
  hasAllowedRole,
  signTimed,
  verifyTimed,
} from "./auth.js";
import type { WebConfig } from "./config.js";
import {
  OAuthError,
  exchangeCode,
  fetchCurrentUser,
  fetchGuildMemberRoles,
} from "./discord.js";
import type { DataSource } from "./types.js";
import { renderAnnouncementsPage } from "./views/announcements.js";
import { renderDailyPage } from "./views/daily.js";
import { renderEventsPage } from "./views/events.js";
import { renderLoginPage } from "./views/login.js";
import { renderOverviewPage } from "./views/overview.js";
import { renderRankingPage } from "./views/ranking.js";

export interface AppDeps {
  config: WebConfig;
  source: DataSource;
  fetchImpl?: typeof fetch;
  now?: () => Date;
  randomState?: () => string;
}

const STATE_TTL_SECONDS = 10 * 60;
const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;
const DISPLAY_USER_NAME = "運営";
const DISCORD_USER_ID_PATTERN = /^\d{17,20}$/;

const GENERIC_ERROR_PAGE = `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>エラー | RGA 運営ダッシュボード</title>
</head>
<body>
<main>
<h1>エラーが発生しました</h1>
<p>時間をおいて再度お試しください。</p>
</main>
</body>
</html>`;

const BAD_REQUEST_PAGE = `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>認証エラー | RGA 運営ダッシュボード</title>
</head>
<body>
<main>
<h1>認証エラー</h1>
<p>認証リクエストが不正です。もう一度ログインしてください。</p>
</main>
</body>
</html>`;

const NOT_ALLOWED_MESSAGE = "運営ロールが必要です";
const OAUTH_FAILURE_MESSAGE =
  "Discord 認証に失敗しました。時間をおいて再度お試しください。";

function secondsOf(date: Date): number {
  return Math.floor(date.getTime() / 1000);
}

function baseCookieOptions(config: WebConfig) {
  return {
    httpOnly: true,
    sameSite: "Lax" as const,
    path: "/",
    secure: config.appOrigin.startsWith("https://"),
  };
}

/** Return the authenticated userId, or null when the session is missing/invalid. */
function readSessionUserId(
  token: string | undefined,
  config: WebConfig,
  now: Date,
): string | null {
  const userId = verifyTimed(
    token,
    config.sessionSecret,
    secondsOf(now),
    "session",
  );
  return userId !== null && DISCORD_USER_ID_PATTERN.test(userId)
    ? userId
    : null;
}

export function createApp(deps: AppDeps): Hono {
  const { config, source } = deps;
  const fetchImpl = deps.fetchImpl ?? fetch;
  const nowFn = deps.now ?? (() => new Date());
  const randomState = deps.randomState ?? (() => crypto.randomUUID());

  const app = new Hono();

  app.get("/healthz", (c) => c.text("ok"));

  app.get("/auth/login", (c) => {
    const now = nowFn();
    const state = randomState();
    const signedState = signTimed(
      state,
      config.sessionSecret,
      secondsOf(now),
      STATE_TTL_SECONDS,
      "oauth-state",
    );
    setCookie(c, STATE_COOKIE, signedState, {
      ...baseCookieOptions(config),
      maxAge: STATE_TTL_SECONDS,
    });
    c.header("Cache-Control", "no-store");
    return c.redirect(buildAuthorizeUrl(config, state), 302);
  });

  app.get("/auth/callback", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    const stateParam = c.req.query("state");
    const codeParam = c.req.query("code");
    const stateCookie = getCookie(c, STATE_COOKIE);
    const verifiedState = verifyTimed(
      stateCookie,
      config.sessionSecret,
      secondsOf(now),
      "oauth-state",
    );
    if (
      verifiedState === null ||
      verifiedState.length === 0 ||
      stateParam === undefined ||
      stateParam !== verifiedState
    ) {
      deleteCookie(c, STATE_COOKIE, baseCookieOptions(config));
      return c.html(BAD_REQUEST_PAGE, 400);
    }
    if (codeParam === undefined || codeParam.length === 0) {
      deleteCookie(c, STATE_COOKIE, baseCookieOptions(config));
      return c.html(BAD_REQUEST_PAGE, 400);
    }

    let userId: string;
    try {
      const accessToken = await exchangeCode(codeParam, config, fetchImpl);
      const user = await fetchCurrentUser(accessToken, fetchImpl);
      const roles = await fetchGuildMemberRoles(
        accessToken,
        config.discordGuildId,
        fetchImpl,
      );
      if (!hasAllowedRole(roles, config.allowedRoleIds)) {
        deleteCookie(c, STATE_COOKIE, baseCookieOptions(config));
        return c.html(await renderLoginPage(NOT_ALLOWED_MESSAGE), 403);
      }
      userId = user.id;
    } catch (error) {
      if (error instanceof OAuthError) {
        deleteCookie(c, STATE_COOKIE, baseCookieOptions(config));
        return c.html(await renderLoginPage(OAUTH_FAILURE_MESSAGE), 502);
      }
      throw error;
    }

    const signedSession = signTimed(
      userId,
      config.sessionSecret,
      secondsOf(now),
      SESSION_TTL_SECONDS,
      "session",
    );
    setCookie(c, SESSION_COOKIE, signedSession, {
      ...baseCookieOptions(config),
      maxAge: SESSION_TTL_SECONDS,
    });
    deleteCookie(c, STATE_COOKIE, baseCookieOptions(config));
    return c.redirect("/", 302);
  });

  app.post("/auth/logout", (c) => {
    deleteCookie(c, SESSION_COOKIE, baseCookieOptions(config));
    c.header("Cache-Control", "no-store");
    return c.redirect("/auth/login", 302);
  });

  app.get("/", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    if (
      readSessionUserId(getCookie(c, SESSION_COOKIE), config, now) === null
    ) {
      return c.redirect("/auth/login", 302);
    }
    const key = parsePeriod(c.req.query("days"), "30");
    const range = resolveRange(key, now);
    const data = await source.overview(config.discordGuildId, range, now);
    return c.html(
      String(await renderOverviewPage(data, key, DISPLAY_USER_NAME)),
    );
  });

  app.get("/announcements", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    if (
      readSessionUserId(getCookie(c, SESSION_COOKIE), config, now) === null
    ) {
      return c.redirect("/auth/login", 302);
    }
    const key = parsePeriod(c.req.query("days"), "30");
    const sort =
      c.req.query("sort") === "reactions" ? "reactions" : "newest";
    const language = parseLanguage(c.req.query("lang"));
    const range = resolveRange(key, now);
    const data = await source.announcements(
      config.discordGuildId,
      range,
      sort,
      language,
    );
    return c.html(String(await renderAnnouncementsPage(data, key)));
  });

  app.get("/events", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    if (
      readSessionUserId(getCookie(c, SESSION_COOKIE), config, now) === null
    ) {
      return c.redirect("/auth/login", 302);
    }
    const key = parsePeriod(c.req.query("days"), "30");
    const sort =
      c.req.query("sort") === "reactions" ? "reactions" : "newest";
    const language = parseLanguage(c.req.query("lang"));
    const range = resolveRange(key, now);
    const data = await source.events(
      config.discordGuildId,
      range,
      sort,
      language,
    );
    return c.html(String(await renderEventsPage(data, key)));
  });

  app.get("/ranking", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    if (
      readSessionUserId(getCookie(c, SESSION_COOKIE), config, now) === null
    ) {
      return c.redirect("/auth/login", 302);
    }
    const key = parsePeriod(c.req.query("days"), "30");
    const range = resolveRange(key, now);
    const data = await source.ranking(config.discordGuildId, range);
    return c.html(String(await renderRankingPage(data, key)));
  });

  app.get("/daily", async (c) => {
    c.header("Cache-Control", "no-store");
    const now = nowFn();
    if (
      readSessionUserId(getCookie(c, SESSION_COOKIE), config, now) === null
    ) {
      return c.redirect("/auth/login", 302);
    }
    const key = parsePeriod(c.req.query("days"), "30");
    const range = resolveRange(key, now);
    const data = await source.daily(config.discordGuildId, range);
    return c.html(String(await renderDailyPage(data, key)));
  });

  app.onError((error, c) => {
    const name = error instanceof Error ? error.name : "UnknownError";
    console.error(`Web リクエスト処理でエラーが発生しました: ${name}`);
    return c.html(GENERIC_ERROR_PAGE, 500);
  });

  return app;
}
