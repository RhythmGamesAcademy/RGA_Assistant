import { describe, expect, it } from "vitest";

import {
  SESSION_COOKIE,
  STATE_COOKIE,
  signTimed,
  verifyTimed,
} from "./auth";
import { buildActivityHeatmap } from "./analytics";
import type { DateRange } from "./analytics";
import { createApp, type AppDeps } from "./app";
import type { WebConfig } from "./config";
import type {
  AnnouncementsData,
  DailyData,
  DataSource,
  EventsData,
  OverviewData,
  RankingData,
} from "./types";

const FIXED_NOW = new Date("2026-12-26T03:00:00.000Z");
const NOW_SECONDS = Math.floor(FIXED_NOW.getTime() / 1000);
const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;
const STATE_TTL_SECONDS = 10 * 60;
const FIXED_STATE = "fixed-state-value";

const config: WebConfig = {
  databaseUrl: "postgres://fake-user:fake-pass@example.test/analytics",
  discordClientId: "123456789012345678",
  discordClientSecret: "fake-client-secret-value",
  discordGuildId: "987654321098765432",
  allowedRoleIds: ["role-allowed"],
  sessionSecret: "fake-session-secret-value",
  appOrigin: "https://analytics.example.test",
};

const FAKE_ACCESS_TOKEN = "fake-access-token-value";
const FAKE_DISCORD_ERROR_BODY = "fake-discord-error-body-secret";
const FAKE_DB_ERROR_DETAIL = "fake-db-error-detail-secret";

interface RecordedCalls {
  overview: { guildId: string; range: DateRange; now?: Date }[];
  announcements: {
    guildId: string;
    range: DateRange;
    sort: string;
    language: string;
  }[];
  events: {
    guildId: string;
    range: DateRange;
    sort: string;
    language: string;
  }[];
  ranking: { guildId: string; range: DateRange }[];
  daily: { guildId: string; range: DateRange }[];
}

function makeOverview(range: DateRange): OverviewData {
  return {
    range,
    messageCount: 10,
    activeUsers: 3,
    averageMessagesPerDay: null,
    topDay: null,
    announcementCount: 0,
    daily: [],
    ranking: [],
    heatmap: buildActivityHeatmap([], []),
    bestSlot: null,
    latestAnnouncements: [],
  };
}

function makeSource(): { source: DataSource; calls: RecordedCalls } {
  const calls: RecordedCalls = {
    overview: [],
    announcements: [],
    events: [],
    ranking: [],
    daily: [],
  };
  const source: DataSource = {
    async overview(guildId, range, now) {
      calls.overview.push({ guildId, range, now });
      return makeOverview(range);
    },
    async announcements(
      guildId,
      range,
      sort,
      language,
    ): Promise<AnnouncementsData> {
      calls.announcements.push({ guildId, range, sort, language });
      return { range, sort, language, announcements: [] };
    },
    async events(
      guildId,
      range,
      sort,
      language,
    ): Promise<EventsData> {
      calls.events.push({ guildId, range, sort, language });
      return { range, sort, language, events: [] };
    },
    async ranking(guildId, range): Promise<RankingData> {
      calls.ranking.push({ guildId, range });
      return { range, ranking: [] };
    },
    async daily(guildId, range): Promise<DailyData> {
      calls.daily.push({ guildId, range });
      return { range, days: [], announcementsByDate: {} };
    },
  };
  return { source, calls };
}

function setup(overrides: Partial<AppDeps> = {}) {
  const { source, calls } = makeSource();
  const deps: AppDeps = {
    config,
    source,
    fetchImpl: (async () => {
      throw new Error("unexpected Discord fetch");
    }) as unknown as typeof fetch,
    now: () => FIXED_NOW,
    randomState: () => FIXED_STATE,
    ...overrides,
  };
  return { app: createApp(deps), calls, source };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function makeDiscordFetch(options: {
  tokenStatus?: number;
  tokenBody?: unknown;
  userStatus?: number;
  memberStatus?: number;
  roles?: string[];
  user?: { id: string; username: string };
} = {}): { fetchImpl: typeof fetch; urls: string[] } {
  const urls: string[] = [];
  const fetchImpl = (async (input: string | URL | Request) => {
    const url = String(input);
    urls.push(url);
    if (url === "https://discord.com/api/v10/oauth2/token") {
      const status = options.tokenStatus ?? 200;
      if (status !== 200) {
        return jsonResponse(
          options.tokenBody ?? {
            error: "invalid_grant",
            error_description: FAKE_DISCORD_ERROR_BODY,
          },
          status,
        );
      }
      return jsonResponse(
        options.tokenBody ?? { access_token: FAKE_ACCESS_TOKEN },
      );
    }
    if (url === "https://discord.com/api/v10/users/@me") {
      const status = options.userStatus ?? 200;
      if (status !== 200) {
        return jsonResponse({ message: FAKE_DISCORD_ERROR_BODY }, status);
      }
      return jsonResponse(
        options.user ?? { id: "123456789012345678", username: "fake-user" },
      );
    }
    if (
      url ===
      `https://discord.com/api/v10/users/@me/guilds/${config.discordGuildId}/member`
    ) {
      const status = options.memberStatus ?? 200;
      if (status !== 200) {
        return jsonResponse({ message: FAKE_DISCORD_ERROR_BODY }, status);
      }
      return jsonResponse({ roles: options.roles ?? ["role-allowed"] });
    }
    throw new Error(`unexpected Discord URL: ${url}`);
  }) as unknown as typeof fetch;
  return { fetchImpl, urls };
}

function getSetCookies(response: Response): string[] {
  return response.headers.getSetCookie();
}

function findSetCookie(response: Response, name: string): string | undefined {
  return getSetCookies(response).find((cookie) =>
    cookie.startsWith(`${name}=`),
  );
}

function cookieValue(response: Response, name: string): string | undefined {
  const header = findSetCookie(response, name);
  if (header === undefined) {
    return undefined;
  }
  const pair = header.split(";")[0];
  return pair.slice(name.length + 1);
}

function cookieHeader(name: string, value: string): string {
  return `${name}=${value}`;
}

function sessionCookie(
  userId = "123456789012345678",
  nowSeconds = NOW_SECONDS,
  ttlSeconds = SESSION_TTL_SECONDS,
): [string, string] {
  return [
    SESSION_COOKIE,
    signTimed(
      userId,
      config.sessionSecret,
      nowSeconds,
      ttlSeconds,
      "session",
    ),
  ];
}

async function startLogin(
  app: ReturnType<typeof setup>["app"],
): Promise<{ stateCookieValue: string; stateParam: string }> {
  const login = await app.request("http://localhost/auth/login");
  expect(login.status).toBe(302);
  const stateCookieValue = cookieValue(login, STATE_COOKIE);
  expect(stateCookieValue).toBeTruthy();
  const location = login.headers.get("location");
  expect(location).toBeTruthy();
  const authorizeUrl = new URL(location as string);
  const stateParam = authorizeUrl.searchParams.get("state");
  expect(stateParam).toBeTruthy();
  return {
    stateCookieValue: stateCookieValue as string,
    stateParam: stateParam as string,
  };
}

describe("GET /healthz", () => {
  it("認証なしで 200 と ok を返し、データソースを呼ばない", async () => {
    const { app, calls } = setup();
    const res = await app.request("http://localhost/healthz");
    expect(res.status).toBe(200);
    expect(await res.text()).toBe("ok");
    expect(calls.overview).toHaveLength(0);
    expect(calls.announcements).toHaveLength(0);
    expect(calls.events).toHaveLength(0);
    expect(calls.ranking).toHaveLength(0);
    expect(calls.daily).toHaveLength(0);
  });
});

describe("認証ガード", () => {
  for (const path of [
    "/",
    "/announcements",
    "/events",
    "/ranking",
    "/daily",
  ]) {
    it(`未ログインの ${path} は /auth/login へ 302`, async () => {
      const { app, calls } = setup();
      const res = await app.request(`http://localhost${path}`);
      expect(res.status).toBe(302);
      expect(res.headers.get("location")).toBe("/auth/login");
      expect(res.headers.get("cache-control")).toBe("no-store");
      expect(calls.overview).toHaveLength(0);
      expect(calls.announcements).toHaveLength(0);
      expect(calls.events).toHaveLength(0);
      expect(calls.ranking).toHaveLength(0);
      expect(calls.daily).toHaveLength(0);
    });
  }

  it("OAuth state トークンをセッション Cookie に流用しても認証されない", async () => {
    const { app, calls } = setup();
    const { stateCookieValue } = await startLogin(app);
    const res = await app.request("http://localhost/", {
      headers: {
        Cookie: cookieHeader(SESSION_COOKIE, stateCookieValue),
      },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
    expect(calls.overview).toHaveLength(0);
  });

  it("Discord のユーザーID形式でないセッション Cookie は拒否する", async () => {
    const { app, calls } = setup();
    const token = signTimed(
      "not-a-discord-id",
      config.sessionSecret,
      NOW_SECONDS,
      SESSION_TTL_SECONDS,
      "session",
    );
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(SESSION_COOKIE, token) },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
    expect(calls.overview).toHaveLength(0);
  });

  it("改ざんされたセッション Cookie では / を表示せず /auth/login へ 302", async () => {
    const { app, calls } = setup();
    const [name, token] = sessionCookie();
    const tampered =
      token.slice(0, -1) + (token.endsWith("0") ? "1" : "0");
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(name, tampered) },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
    expect(calls.overview).toHaveLength(0);
  });

  it("期限切れのセッション Cookie では / を表示せず /auth/login へ 302", async () => {
    const { app, calls } = setup();
    const [name, expired] = sessionCookie(
      "123456789012345678",
      NOW_SECONDS - 10_000,
      60,
    );
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(name, expired) },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
    expect(calls.overview).toHaveLength(0);
  });

  it("別の secret で署名されたセッション Cookie は拒否する", async () => {
    const { app } = setup();
    const forged = signTimed(
      "123456789012345678",
      "different-session-secret",
      NOW_SECONDS,
      SESSION_TTL_SECONDS,
      "session",
    );
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(SESSION_COOKIE, forged) },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
  });
});

describe("GET /auth/login", () => {
  it("署名付き state Cookie を設定し Discord 認可 URL へ 302 する", async () => {
    const { app } = setup();
    const res = await app.request("http://localhost/auth/login");
    expect(res.status).toBe(302);
    expect(res.headers.get("cache-control")).toBe("no-store");

    const location = res.headers.get("location");
    expect(location).toBeTruthy();
    const authorizeUrl = new URL(location as string);
    expect(
      `${authorizeUrl.origin}${authorizeUrl.pathname}`,
    ).toBe("https://discord.com/oauth2/authorize");
    expect(authorizeUrl.searchParams.get("client_id")).toBe(
      config.discordClientId,
    );
    expect(authorizeUrl.searchParams.get("response_type")).toBe("code");
    expect(authorizeUrl.searchParams.get("scope")).toBe(
      "identify guilds.members.read",
    );
    expect(authorizeUrl.searchParams.get("redirect_uri")).toBe(
      `${config.appOrigin}/auth/callback`,
    );
    expect(authorizeUrl.searchParams.get("state")).toBe(FIXED_STATE);

    const header = findSetCookie(res, STATE_COOKIE);
    expect(header).toBeDefined();
    const stateCookie = header as string;
    expect(stateCookie).toContain("HttpOnly");
    expect(stateCookie).toContain("SameSite=Lax");
    expect(stateCookie).toContain("Path=/");
    expect(stateCookie).toContain("Secure");
    expect(stateCookie).toContain(`Max-Age=${STATE_TTL_SECONDS}`);

    const value = cookieValue(res, STATE_COOKIE);
    expect(value).toBeTruthy();
    expect(
      verifyTimed(value, config.sessionSecret, NOW_SECONDS, "oauth-state"),
    ).toBe(FIXED_STATE);
    expect(
      verifyTimed(
        value,
        config.sessionSecret,
        NOW_SECONDS + STATE_TTL_SECONDS,
        "oauth-state",
      ),
    ).toBeNull();
    expect(location).not.toContain(config.discordClientSecret);
    expect(location).not.toContain(config.sessionSecret);
  });

  it("http の APP_ORIGIN では Secure を付けない", async () => {
    const httpConfig: WebConfig = {
      ...config,
      appOrigin: "http://localhost:3000",
    };
    const { app } = setup({ config: httpConfig });
    const res = await app.request("http://localhost/auth/login");
    expect(res.status).toBe(302);
    const header = findSetCookie(res, STATE_COOKIE) as string;
    expect(header).toBeDefined();
    expect(header).toContain("HttpOnly");
    expect(header).toContain("SameSite=Lax");
    expect(header).toContain("Path=/");
    expect(header).not.toContain("Secure");
  });
});

describe("GET /auth/callback", () => {
  it("state Cookie がない場合は 400 でセッションを設定しない", async () => {
    const { fetchImpl, urls } = makeDiscordFetch();
    const { app } = setup({ fetchImpl });
    const res = await app.request(
      `http://localhost/auth/callback?state=${FIXED_STATE}&code=fake-code`,
    );
    expect(res.status).toBe(400);
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(urls).toHaveLength(0);
  });

  it("state クエリと Cookie の値が一致しない場合は 400", async () => {
    const { fetchImpl, urls } = makeDiscordFetch();
    const { app } = setup({ fetchImpl });
    const { stateCookieValue } = await startLogin(app);
    const res = await app.request(
      "http://localhost/auth/callback?state=other-state&code=fake-code",
      {
        headers: {
          Cookie: cookieHeader(STATE_COOKIE, stateCookieValue),
        },
      },
    );
    expect(res.status).toBe(400);
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(urls).toHaveLength(0);
  });

  it("セッション用に署名されたトークンは state Cookie として受け付けない", async () => {
    const { fetchImpl, urls } = makeDiscordFetch();
    const { app } = setup({ fetchImpl });
    const sessionToken = signTimed(
      "123456789012345678",
      config.sessionSecret,
      NOW_SECONDS,
      SESSION_TTL_SECONDS,
      "session",
    );
    const res = await app.request(
      "http://localhost/auth/callback?state=123456789012345678&code=fake-code",
      {
        headers: {
          Cookie: cookieHeader(STATE_COOKIE, sessionToken),
        },
      },
    );
    expect(res.status).toBe(400);
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(urls).toHaveLength(0);
  });

  it("改ざん・期限切れの state Cookie は 400", async () => {
    const { fetchImpl, urls } = makeDiscordFetch();
    const { app } = setup({ fetchImpl });
    const { stateCookieValue } = await startLogin(app);
    const tampered =
      stateCookieValue.slice(0, -1) +
      (stateCookieValue.endsWith("0") ? "1" : "0");
    const tamperedRes = await app.request(
      `http://localhost/auth/callback?state=${FIXED_STATE}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, tampered) },
      },
    );
    expect(tamperedRes.status).toBe(400);
    expect(findSetCookie(tamperedRes, SESSION_COOKIE)).toBeUndefined();

    const expiredState = signTimed(
      FIXED_STATE,
      config.sessionSecret,
      NOW_SECONDS - 1_000,
      STATE_TTL_SECONDS,
      "oauth-state",
    );
    const expiredRes = await app.request(
      `http://localhost/auth/callback?state=${FIXED_STATE}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, expiredState) },
      },
    );
    expect(expiredRes.status).toBe(400);
    expect(findSetCookie(expiredRes, SESSION_COOKIE)).toBeUndefined();
    expect(urls).toHaveLength(0);
  });

  it("code がない場合は 400", async () => {
    const { fetchImpl, urls } = makeDiscordFetch();
    const { app } = setup({ fetchImpl });
    const { stateCookieValue } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${FIXED_STATE}`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(400);
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(urls).toHaveLength(0);
  });

  it("許可ロールがない場合は 403 のログインページでセッションを設定しない", async () => {
    const { fetchImpl, urls } = makeDiscordFetch({ roles: ["role-other"] });
    const { app } = setup({ fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(403);
    const body = await res.text();
    expect(body).toContain("運営ロールが必要です");
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(cookieValue(res, STATE_COOKIE)).toBe("");
    expect(body).not.toContain(config.sessionSecret);
    expect(body).not.toContain(config.discordClientSecret);
    expect(urls).toHaveLength(3);
  });

  it("許可ロールがある場合は署名済み userId のセッションを設定し / へ 302、state Cookie を削除する", async () => {
    const { fetchImpl, urls } = makeDiscordFetch({
      roles: ["role-other", "role-allowed"],
    });
    const { app } = setup({ fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/");
    expect(urls).toEqual([
      "https://discord.com/api/v10/oauth2/token",
      "https://discord.com/api/v10/users/@me",
      `https://discord.com/api/v10/users/@me/guilds/${config.discordGuildId}/member`,
    ]);

    const sessionHeader = findSetCookie(res, SESSION_COOKIE);
    expect(sessionHeader).toBeDefined();
    const header = sessionHeader as string;
    expect(header).toContain("HttpOnly");
    expect(header).toContain("SameSite=Lax");
    expect(header).toContain("Path=/");
    expect(header).toContain("Secure");
    expect(header).toContain(`Max-Age=${SESSION_TTL_SECONDS}`);

    const value = cookieValue(res, SESSION_COOKIE);
    expect(value).toBeTruthy();
    expect(
      verifyTimed(value, config.sessionSecret, NOW_SECONDS, "session"),
    ).toBe("123456789012345678");
    expect(
      verifyTimed(
        value,
        config.sessionSecret,
        NOW_SECONDS + SESSION_TTL_SECONDS,
        "session",
      ),
    ).toBeNull();

    const payload = (value as string).split(".")[0];
    expect(Buffer.from(payload, "base64url").toString("utf8")).toBe(
      "123456789012345678",
    );
    expect(header).not.toContain(config.sessionSecret);
    expect(header).not.toContain(config.discordClientSecret);
    expect(header).not.toContain(FAKE_ACCESS_TOKEN);
    expect(header).not.toContain("fake-user");

    const stateHeader = findSetCookie(res, STATE_COOKIE);
    expect(stateHeader).toBeDefined();
    expect(cookieValue(res, STATE_COOKIE)).toBe("");
    expect(stateHeader).toContain("Max-Age=0");
    expect(stateHeader).toContain("Path=/");
  });

  it("http の APP_ORIGIN では成功時のセッション Cookie に Secure を付けない", async () => {
    const httpConfig: WebConfig = {
      ...config,
      appOrigin: "http://localhost:3000",
    };
    const { fetchImpl } = makeDiscordFetch();
    const { app } = setup({ config: httpConfig, fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(302);
    const header = findSetCookie(res, SESSION_COOKIE) as string;
    expect(header).toBeDefined();
    expect(header).toContain("HttpOnly");
    expect(header).toContain("SameSite=Lax");
    expect(header).toContain("Path=/");
    expect(header).not.toContain("Secure");
  });

  it("トークン交換が失敗した場合は 502 の汎用エラーページで secret や応答本文を含まない", async () => {
    const { fetchImpl } = makeDiscordFetch({
      tokenStatus: 400,
      tokenBody: {
        error: "invalid_grant",
        error_description: FAKE_DISCORD_ERROR_BODY,
      },
    });
    const { app } = setup({ fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(502);
    const body = await res.text();
    expect(body).toContain("Discord 認証に失敗しました");
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(cookieValue(res, STATE_COOKIE)).toBe("");
    expect(body).not.toContain(config.discordClientSecret);
    expect(body).not.toContain(config.sessionSecret);
    expect(body).not.toContain(FAKE_ACCESS_TOKEN);
    expect(body).not.toContain(FAKE_DISCORD_ERROR_BODY);
    expect(body).not.toContain("invalid_grant");
    expect(body).not.toContain("OAuthError");
    expect(body).not.toContain("    at ");
  });

  it("メンバー取得が失敗した場合も 502 の汎用エラーページになる", async () => {
    const { fetchImpl } = makeDiscordFetch({ memberStatus: 403 });
    const { app } = setup({ fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const res = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(res.status).toBe(502);
    const body = await res.text();
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(body).not.toContain(FAKE_DISCORD_ERROR_BODY);
    expect(body).not.toContain(config.discordClientSecret);
  });
});

describe("ログイン済みページ", () => {
  it("GET / は 200 で概要を表示し、既定 30 日範囲を source に渡す", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("text/html");
    expect(res.headers.get("cache-control")).toBe("no-store");
    const body = await res.text();
    expect(body).toContain("学園の活動状況");
    expect(body).toContain("運営");
    expect(calls.overview).toHaveLength(1);
    expect(calls.overview[0]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "30",
        startDate: "2026-11-27",
        endDate: "2026-12-26",
      },
      now: FIXED_NOW,
    });
  });

  it("GET /?days=7 は 7 日範囲を source に渡す", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/?days=7", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(calls.overview).toHaveLength(1);
    expect(calls.overview[0].range).toEqual({
      key: "7",
      startDate: "2026-12-20",
      endDate: "2026-12-26",
    });
  });

  it("GET /?days=all は 2026-08-12 開始の全期間を source に渡す", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/?days=all", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(calls.overview[0].range).toEqual({
      key: "all",
      startDate: "2026-08-12",
      endDate: "2026-12-26",
    });
  });

  it("GET /announcements は 200 で既定 newest・30 日を渡す", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/announcements", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    const body = await res.text();
    expect(body).toContain("告知分析");
    expect(calls.announcements).toHaveLength(1);
    expect(calls.announcements[0]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "30",
        startDate: "2026-11-27",
        endDate: "2026-12-26",
      },
      sort: "newest",
      language: "ja",
    });
  });

  it("GET /announcements?days=7&sort=reactions&lang=en は range・sort・言語を渡す", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request(
      "http://localhost/announcements?days=7&sort=reactions&lang=en",
      {
        headers: { Cookie: cookieHeader(name, value) },
      },
    );
    expect(res.status).toBe(200);
    expect(calls.announcements).toHaveLength(1);
    expect(calls.announcements[0]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "7",
        startDate: "2026-12-20",
        endDate: "2026-12-26",
      },
      sort: "reactions",
      language: "en",
    });
  });

  it("不正な days / sort / lang は既定値にフォールバックする", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request(
      "http://localhost/announcements?days=999&sort=unknown&lang=fr",
      {
        headers: { Cookie: cookieHeader(name, value) },
      },
    );
    expect(res.status).toBe(200);
    expect(calls.announcements[0].range.key).toBe("30");
    expect(calls.announcements[0].sort).toBe("newest");
    expect(calls.announcements[0].language).toBe("ja");
  });

  it("GET /events は 200 で既定 newest・30 日・ja を渡し、days・sort・lang も反映する", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/events", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    const body = await res.text();
    expect(body).toContain("イベント告知");
    expect(calls.events).toHaveLength(1);
    expect(calls.events[0]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "30",
        startDate: "2026-11-27",
        endDate: "2026-12-26",
      },
      sort: "newest",
      language: "ja",
    });

    const resFiltered = await app.request(
      "http://localhost/events?days=7&sort=reactions&lang=en",
      {
        headers: { Cookie: cookieHeader(name, value) },
      },
    );
    expect(resFiltered.status).toBe(200);
    expect(calls.events[1]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "7",
        startDate: "2026-12-20",
        endDate: "2026-12-26",
      },
      sort: "reactions",
      language: "en",
    });
  });

  it("GET /ranking は 200 で期間範囲を source に渡し、days=7 も反映する", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/ranking", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    const body = await res.text();
    expect(body).toContain("発言数ランキング");
    expect(calls.ranking).toEqual([
      {
        guildId: config.discordGuildId,
        range: {
          key: "30",
          startDate: "2026-11-27",
          endDate: "2026-12-26",
        },
      },
    ]);

    const res7 = await app.request("http://localhost/ranking?days=7", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res7.status).toBe(200);
    expect(calls.ranking[1].range).toEqual({
      key: "7",
      startDate: "2026-12-20",
      endDate: "2026-12-26",
    });
  });

  it("GET /daily は 200 で既定 30 日範囲を渡し、days=90 も渡せる", async () => {
    const { app, calls } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/daily", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.text()).toContain("日別データ");
    expect(calls.daily[0]).toEqual({
      guildId: config.discordGuildId,
      range: {
        key: "30",
        startDate: "2026-11-27",
        endDate: "2026-12-26",
      },
    });

    const res90 = await app.request("http://localhost/daily?days=90", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res90.status).toBe(200);
    expect(calls.daily[1].range).toEqual({
      key: "90",
      startDate: "2026-09-28",
      endDate: "2026-12-26",
    });
  });

  it("ログイン成功で得たセッション Cookie でそのまま / を表示できる", async () => {
    const { fetchImpl } = makeDiscordFetch();
    const { app, calls } = setup({ fetchImpl });
    const { stateCookieValue, stateParam } = await startLogin(app);
    const callback = await app.request(
      `http://localhost/auth/callback?state=${encodeURIComponent(stateParam)}&code=fake-code`,
      {
        headers: { Cookie: cookieHeader(STATE_COOKIE, stateCookieValue) },
      },
    );
    expect(callback.status).toBe(302);
    const sessionValue = cookieValue(callback, SESSION_COOKIE) as string;
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(SESSION_COOKIE, sessionValue) },
    });
    expect(res.status).toBe(200);
    expect(await res.text()).toContain("学園の活動状況");
    expect(calls.overview).toHaveLength(1);
  });
});

describe("POST /auth/logout", () => {
  it("セッション Cookie を削除して /auth/login へ 302 する", async () => {
    const { app } = setup();
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/auth/logout", {
      method: "POST",
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/auth/login");
    const header = findSetCookie(res, SESSION_COOKIE);
    expect(header).toBeDefined();
    const cookie = header as string;
    expect(cookie.startsWith(`${SESSION_COOKIE}=;`)).toBe(true);
    expect(cookie).toContain("Max-Age=0");
    expect(cookie).toContain("Path=/");
    expect(cookie).toContain("HttpOnly");
    expect(cookie).toContain("SameSite=Lax");
  });
});

describe("予期しないエラー", () => {
  it("データソースの例外は 500 の汎用エラーページになり、詳細を露出しない", async () => {
    const { source } = makeSource();
    source.overview = async () => {
      throw new Error(FAKE_DB_ERROR_DETAIL);
    };
    const { app } = setup({ source });
    const [name, value] = sessionCookie();
    const res = await app.request("http://localhost/", {
      headers: { Cookie: cookieHeader(name, value) },
    });
    expect(res.status).toBe(500);
    const body = await res.text();
    expect(body).toContain("エラーが発生しました");
    expect(findSetCookie(res, SESSION_COOKIE)).toBeUndefined();
    expect(body).not.toContain(FAKE_DB_ERROR_DETAIL);
    expect(body).not.toContain(config.sessionSecret);
    expect(body).not.toContain(config.discordClientSecret);
    expect(body).not.toContain(config.databaseUrl);
    expect(body).not.toContain("    at ");
  });
});
