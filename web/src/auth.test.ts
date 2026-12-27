import { describe, expect, it } from "vitest";

import {
  SESSION_COOKIE,
  STATE_COOKIE,
  buildAuthorizeUrl,
  hasAllowedRole,
  signTimed,
  verifyTimed,
} from "./auth";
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

describe("cookie 名", () => {
  it("セッション Cookie 名と state Cookie 名を公開する", () => {
    expect(SESSION_COOKIE).toBe("rga_session");
    expect(STATE_COOKIE).toBe("rga_oauth_state");
  });
});

describe("signTimed / verifyTimed", () => {
  const secret = "super-secret-session-key";

  it("署名した値を検証で復元できる", () => {
    const token = signTimed("user-42", secret, 1_000, 60, "session");
    expect(token.split(".")).toHaveLength(3);
    expect(verifyTimed(token, secret, 1_000, "session")).toBe("user-42");
    expect(verifyTimed(token, secret, 1_059, "session")).toBe("user-42");
  });

  it("日本語を含む値もラウンドトリップできる", () => {
    const token = signTimed(
      "ユーザー:太郎",
      secret,
      1_000,
      60,
      "session",
    );
    expect(verifyTimed(token, secret, 1_010, "session")).toBe(
      "ユーザー:太郎",
    );
  });

  it("形式は <base64url(value)>.<exp>.<hmacSha256Hex> になる", () => {
    const token = signTimed("abc", secret, 1_000, 60, "session");
    const [payload, exp, sig] = token.split(".");
    expect(exp).toBe("1060");
    expect(payload).toBe(Buffer.from("abc", "utf8").toString("base64url"));
    expect(sig).toMatch(/^[0-9a-f]{64}$/);
  });

  it("1文字改ざんしたトークンは null を返す", () => {
    const token = signTimed("user-42", secret, 1_000, 60, "session");
    const [payload, exp, sig] = token.split(".");

    const tamperedPayload =
      payload.slice(0, -1) + (payload.endsWith("A") ? "B" : "A");
    const alteredSig =
      sig.slice(0, -1) + (sig.endsWith("0") ? "1" : "0");

    expect(
      verifyTimed(
        `${tamperedPayload}.${exp}.${sig}`,
        secret,
        1_000,
        "session",
      ),
    ).toBeNull();
    expect(
      verifyTimed(
        `${payload}.${Number(exp) + 1}.${sig}`,
        secret,
        1_000,
        "session",
      ),
    ).toBeNull();
    expect(
      verifyTimed(
        `${payload}.${exp}.${alteredSig}`,
        secret,
        1_000,
        "session",
      ),
    ).toBeNull();
  });

  it("期限切れ（exp+1）は null を返す", () => {
    const token = signTimed("user-42", secret, 1_000, 60, "session");
    expect(verifyTimed(token, secret, 1_061, "session")).toBeNull();
  });

  it("別の secret では検証できない", () => {
    const token = signTimed("user-42", secret, 1_000, 60, "session");
    expect(verifyTimed(token, "other-secret", 1_000, "session")).toBeNull();
  });

  it("用途が異なるトークンは検証できない（state を session に流用不可）", () => {
    const token = signTimed("state-value", secret, 1_000, 60, "oauth-state");
    expect(verifyTimed(token, secret, 1_000, "session")).toBeNull();
    expect(verifyTimed(token, secret, 1_000, "oauth-state")).toBe(
      "state-value",
    );

    const session = signTimed("user-42", secret, 1_000, 600, "session");
    expect(verifyTimed(session, secret, 1_000, "oauth-state")).toBeNull();
  });

  it("形式不正・undefined は null を返す", () => {
    expect(verifyTimed(undefined, secret, 1_000, "session")).toBeNull();
    expect(verifyTimed("", secret, 1_000, "session")).toBeNull();
    expect(verifyTimed("abc", secret, 1_000, "session")).toBeNull();
    expect(verifyTimed("a.b", secret, 1_000, "session")).toBeNull();
    expect(verifyTimed("a.b.c.d", secret, 1_000, "session")).toBeNull();
    expect(verifyTimed("a.notanumber.c", secret, 1_000, "session")).toBeNull();
    const token = signTimed("user-42", secret, 1_000, 60, "session");
    expect(verifyTimed(`${token}.extra`, secret, 1_000, "session")).toBeNull();
  });
});

describe("hasAllowedRole", () => {
  it("ロールが1つでも一致すれば true", () => {
    expect(hasAllowedRole(["999", "222"], ["111", "222"])).toBe(true);
  });

  it("一致するロールがなければ false", () => {
    expect(hasAllowedRole(["999"], ["111", "222"])).toBe(false);
    expect(hasAllowedRole([], ["111"])).toBe(false);
    expect(hasAllowedRole(["111"], [])).toBe(false);
  });
});

describe("buildAuthorizeUrl", () => {
  it("Discord 認可 URL に必要なパラメータを含める", () => {
    const url = new URL(buildAuthorizeUrl(config, "state-xyz"));
    expect(`${url.origin}${url.pathname}`).toBe(
      "https://discord.com/oauth2/authorize",
    );
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("client_id")).toBe(config.discordClientId);
    expect(url.searchParams.get("scope")).toBe("identify guilds.members.read");
    expect(url.searchParams.get("redirect_uri")).toBe(
      "https://analytics.example.test/auth/callback",
    );
    expect(url.searchParams.get("state")).toBe("state-xyz");
  });

  it("リダイレクト URI に appOrigin を使う", () => {
    const url = new URL(
      buildAuthorizeUrl({ ...config, appOrigin: "http://localhost:3000" }, "s"),
    );
    expect(url.searchParams.get("redirect_uri")).toBe(
      "http://localhost:3000/auth/callback",
    );
  });
});
