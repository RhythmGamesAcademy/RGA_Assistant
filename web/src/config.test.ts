import { describe, expect, it } from "vitest";

import { loadWebConfig } from "./config";
import type { WebConfig } from "./config";

const REQUIRED_KEYS = [
  "RGA_ANALYTICS_DATABASE_URL",
  "DISCORD_CLIENT_ID",
  "DISCORD_CLIENT_SECRET",
  "DISCORD_GUILD_ID",
  "DISCORD_ALLOWED_ROLE_IDS",
  "SESSION_SECRET",
  "APP_ORIGIN",
] as const;

function validEnv(): Record<string, string | undefined> {
  return {
    RGA_ANALYTICS_DATABASE_URL: "postgres://readonly:pass@example.test/analytics",
    DISCORD_CLIENT_ID: "123456789012345678",
    DISCORD_CLIENT_SECRET: "client-secret-value",
    DISCORD_GUILD_ID: "987654321098765432",
    DISCORD_ALLOWED_ROLE_IDS: "111, 222 ,, 333 , ",
    SESSION_SECRET: "fake-session-secret-value-1234567890",
    APP_ORIGIN: "https://analytics.example.test",
  };
}

describe("loadWebConfig", () => {
  it("必須項目が揃えば WebConfig を返し、許可ロールIDをカンマ分割・trim する", () => {
    const config: WebConfig = loadWebConfig(validEnv());
    expect(config).toEqual({
      databaseUrl: "postgres://readonly:pass@example.test/analytics",
      discordClientId: "123456789012345678",
      discordClientSecret: "client-secret-value",
      discordGuildId: "987654321098765432",
      allowedRoleIds: ["111", "222", "333"],
      sessionSecret: "fake-session-secret-value-1234567890",
      appOrigin: "https://analytics.example.test",
    });
  });

  it.each(REQUIRED_KEYS)("必須項目 %s が欠落すると変数名を含む Error を投げる", (key) => {
    const env = validEnv();
    delete env[key];
    expect(() => loadWebConfig(env)).toThrowError(new RegExp(key));
  });

  it.each(REQUIRED_KEYS)("必須項目 %s が空白のみでも欠落として Error を投げる", (key) => {
    const env = validEnv();
    env[key] = "   ";
    expect(() => loadWebConfig(env)).toThrowError(new RegExp(key));
  });

  it("エラーメッセージに secret の値を含めない", () => {
    const env = validEnv();
    delete env.DISCORD_CLIENT_ID;
    let message = "";
    try {
      loadWebConfig(env);
    } catch (error) {
      message = error instanceof Error ? error.message : String(error);
    }
    expect(message).toContain("DISCORD_CLIENT_ID");
    expect(message).not.toContain("client-secret-value");
    expect(message).not.toContain("session-secret-value");
  });

  it("許可ロールIDが空要素だけの場合はエラーにする", () => {
    const env = validEnv();
    env.DISCORD_ALLOWED_ROLE_IDS = " , , ";
    expect(() => loadWebConfig(env)).toThrowError(/DISCORD_ALLOWED_ROLE_IDS/);
  });

  it("APP_ORIGIN が末尾スラッシュ付き・パス付き・非 http(s) ならエラーにする", () => {
    for (const origin of [
      "https://analytics.example.test/",
      "https://analytics.example.test/path",
      "ftp://analytics.example.test",
      "not-a-url",
    ]) {
      const env = validEnv();
      env.APP_ORIGIN = origin;
      expect(() => loadWebConfig(env)).toThrowError(/APP_ORIGIN/);
    }
  });

  it("APP_ORIGIN の検証エラーに設定値を含めない", () => {
    const env = validEnv();
    env.APP_ORIGIN = "https://secret-origin.example.test/path";
    let message = "";
    try {
      loadWebConfig(env);
    } catch (error) {
      message = error instanceof Error ? error.message : String(error);
    }
    expect(message).toContain("APP_ORIGIN");
    expect(message).not.toContain("secret-origin.example.test");
  });

  it("SESSION_SECRET が短すぎる場合は値を含めないエラーにする", () => {
    const env = validEnv();
    env.SESSION_SECRET = "short-secret-value";
    let message = "";
    try {
      loadWebConfig(env);
    } catch (error) {
      message = error instanceof Error ? error.message : String(error);
    }
    expect(message).toContain("SESSION_SECRET");
    expect(message).not.toContain("short-secret-value");
  });
});
