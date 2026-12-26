import { describe, expect, it } from "vitest";

import { OAuthError } from "./discord";
import {
  exchangeCode,
  fetchCurrentUser,
  fetchGuildMemberRoles,
} from "./discord";
import type { WebConfig } from "./config";

const config: WebConfig = {
  databaseUrl: "postgres://example.test/analytics",
  discordClientId: "123456789012345678",
  discordClientSecret: "client-secret-value",
  discordGuildId: "987654321098765432",
  allowedRoleIds: ["111", "222"],
  sessionSecret: "session-secret-value",
  appOrigin: "https://analytics.example.test",
};

interface CapturedRequest {
  url: string;
  init: RequestInit | undefined;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function fakeFetch(response: Response | (() => Response)): {
  fetchImpl: typeof fetch;
  calls: CapturedRequest[];
} {
  const calls: CapturedRequest[] = [];
  const fetchImpl = (async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(input), init });
    return typeof response === "function" ? response() : response;
  }) as unknown as typeof fetch;
  return { fetchImpl, calls };
}

describe("exchangeCode", () => {
  it("トークンエンドポイントに Basic 認証とフォーム本文を送り access_token を返す", async () => {
    const { fetchImpl, calls } = fakeFetch(
      jsonResponse({ access_token: "access-token-value", token_type: "Bearer" }),
    );

    const token = await exchangeCode("auth-code-123", config, fetchImpl);
    expect(token).toBe("access-token-value");
    expect(calls).toHaveLength(1);

    const { url, init } = calls[0];
    expect(url).toBe("https://discord.com/api/v10/oauth2/token");
    expect(init?.method).toBe("POST");

    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe(
      `Basic ${Buffer.from(
        `${config.discordClientId}:${config.discordClientSecret}`,
      ).toString("base64")}`,
    );
    expect(headers.get("content-type")).toContain(
      "application/x-www-form-urlencoded",
    );

    const body = new URLSearchParams(String(init?.body));
    expect(body.get("grant_type")).toBe("authorization_code");
    expect(body.get("code")).toBe("auth-code-123");
    expect(body.get("redirect_uri")).toBe(
      "https://analytics.example.test/auth/callback",
    );
    expect(String(init?.body)).not.toContain("client-secret-value");
  });

  it("HTTP エラー時は secret・コード・本文を含まない OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(
      jsonResponse(
        { error: "invalid_grant", detail: "SENSITIVE_BODY_MARKER" },
        400,
      ),
    );

    let caught: unknown;
    try {
      await exchangeCode("auth-code-secret-marker", config, fetchImpl);
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(OAuthError);
    const message = (caught as Error).message;
    expect(message).toContain("400");
    expect(message).not.toContain("SENSITIVE_BODY_MARKER");
    expect(message).not.toContain("client-secret-value");
    expect(message).not.toContain("auth-code-secret-marker");
  });

  it("access_token が欠落したレスポンスは OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(jsonResponse({ token_type: "Bearer" }));
    await expect(exchangeCode("code", config, fetchImpl)).rejects.toBeInstanceOf(
      OAuthError,
    );
  });

  it("通信失敗は元のエラーメッセージを露出しない OAuthError になる", async () => {
    const fetchImpl = (async () => {
      throw new Error("network failure SENSITIVE_NETWORK_MARKER");
    }) as unknown as typeof fetch;

    let caught: unknown;
    try {
      await exchangeCode("code", config, fetchImpl);
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(OAuthError);
    expect((caught as Error).message).not.toContain("SENSITIVE_NETWORK_MARKER");
    expect((caught as Error).message).not.toContain("client-secret-value");
  });
});

describe("fetchCurrentUser", () => {
  it("Bearer トークンで /users/@me を取得し id と username を返す", async () => {
    const { fetchImpl, calls } = fakeFetch(
      jsonResponse({ id: "42", username: "taro", global_name: "Taro" }),
    );

    const user = await fetchCurrentUser("access-token-value", fetchImpl);
    expect(user).toEqual({ id: "42", username: "taro" });

    const { url, init } = calls[0];
    expect(url).toBe("https://discord.com/api/v10/users/@me");
    expect(init?.method ?? "GET").toBe("GET");
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer access-token-value");
  });

  it("HTTP エラー時は本文・トークンを含まない OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(
      jsonResponse({ message: "SENSITIVE_USER_BODY" }, 401),
    );

    let caught: unknown;
    try {
      await fetchCurrentUser("token-secret-marker", fetchImpl);
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(OAuthError);
    const message = (caught as Error).message;
    expect(message).toContain("401");
    expect(message).not.toContain("SENSITIVE_USER_BODY");
    expect(message).not.toContain("token-secret-marker");
  });

  it("id や username が欠落したレスポンスは OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(jsonResponse({ id: "42" }));
    await expect(
      fetchCurrentUser("access-token-value", fetchImpl),
    ).rejects.toBeInstanceOf(OAuthError);
  });
});

describe("fetchGuildMemberRoles", () => {
  it("Bearer トークンで guild member を取得しロール配列を返す", async () => {
    const { fetchImpl, calls } = fakeFetch(
      jsonResponse({ roles: ["111", "222"], nick: "taro" }),
    );

    const roles = await fetchGuildMemberRoles(
      "access-token-value",
      config.discordGuildId,
      fetchImpl,
    );
    expect(roles).toEqual(["111", "222"]);

    const { url, init } = calls[0];
    expect(url).toBe(
      "https://discord.com/api/v10/users/@me/guilds/987654321098765432/member",
    );
    expect(init?.method ?? "GET").toBe("GET");
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer access-token-value");
  });

  it("HTTP エラー時は本文・トークンを含まない OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(
      jsonResponse({ message: "SENSITIVE_GUILD_BODY" }, 404),
    );

    let caught: unknown;
    try {
      await fetchGuildMemberRoles(
        "token-secret-marker",
        config.discordGuildId,
        fetchImpl,
      );
    } catch (error) {
      caught = error;
    }

    expect(caught).toBeInstanceOf(OAuthError);
    const message = (caught as Error).message;
    expect(message).toContain("404");
    expect(message).not.toContain("SENSITIVE_GUILD_BODY");
    expect(message).not.toContain("token-secret-marker");
  });

  it("roles が配列でないレスポンスは OAuthError を投げる", async () => {
    const { fetchImpl } = fakeFetch(jsonResponse({ roles: "111" }));
    await expect(
      fetchGuildMemberRoles("access-token-value", config.discordGuildId, fetchImpl),
    ).rejects.toBeInstanceOf(OAuthError);
  });
});
