export interface WebConfig {
  databaseUrl: string;
  discordClientId: string;
  discordClientSecret: string;
  discordGuildId: string;
  allowedRoleIds: string[];
  sessionSecret: string;
  appOrigin: string;
}

type RequiredEnvKey =
  | "RGA_ANALYTICS_DATABASE_URL"
  | "DISCORD_CLIENT_ID"
  | "DISCORD_CLIENT_SECRET"
  | "DISCORD_GUILD_ID"
  | "DISCORD_ALLOWED_ROLE_IDS"
  | "SESSION_SECRET"
  | "APP_ORIGIN";

const REQUIRED_ENV_KEYS: readonly RequiredEnvKey[] = [
  "RGA_ANALYTICS_DATABASE_URL",
  "DISCORD_CLIENT_ID",
  "DISCORD_CLIENT_SECRET",
  "DISCORD_GUILD_ID",
  "DISCORD_ALLOWED_ROLE_IDS",
  "SESSION_SECRET",
  "APP_ORIGIN",
];

const SESSION_SECRET_MIN_LENGTH = 32;

function validateAppOrigin(value: string): string {
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error(
      "APP_ORIGIN は http(s) のオリジン形式（末尾スラッシュなし）で設定してください",
    );
  }
  if (
    (parsed.protocol !== "https:" && parsed.protocol !== "http:") ||
    parsed.origin !== value
  ) {
    throw new Error(
      "APP_ORIGIN は http(s) のオリジン形式（末尾スラッシュなし）で設定してください",
    );
  }
  return parsed.origin;
}

/**
 * Load and validate web configuration from environment variables.
 * Error messages list only missing variable names, never their values.
 */
export function loadWebConfig(
  env: Record<string, string | undefined>,
): WebConfig {
  const values = new Map<RequiredEnvKey, string>();
  const missing: RequiredEnvKey[] = [];

  for (const key of REQUIRED_ENV_KEYS) {
    const value = env[key]?.trim() ?? "";
    if (value === "") {
      missing.push(key);
    } else {
      values.set(key, value);
    }
  }

  if (missing.length > 0) {
    throw new Error(
      `必須の環境変数が設定されていません: ${missing.join(", ")}`,
    );
  }

  const allowedRoleIds = (values.get("DISCORD_ALLOWED_ROLE_IDS") ?? "")
    .split(",")
    .map((id) => id.trim())
    .filter((id) => id.length > 0);

  if (allowedRoleIds.length === 0) {
    throw new Error(
      "DISCORD_ALLOWED_ROLE_IDS に有効なロールIDが設定されていません",
    );
  }

  const sessionSecret = values.get("SESSION_SECRET") ?? "";
  if (sessionSecret.length < SESSION_SECRET_MIN_LENGTH) {
    throw new Error(
      `SESSION_SECRET は${SESSION_SECRET_MIN_LENGTH}文字以上のランダムな文字列で設定してください`,
    );
  }

  return {
    databaseUrl: values.get("RGA_ANALYTICS_DATABASE_URL") ?? "",
    discordClientId: values.get("DISCORD_CLIENT_ID") ?? "",
    discordClientSecret: values.get("DISCORD_CLIENT_SECRET") ?? "",
    discordGuildId: values.get("DISCORD_GUILD_ID") ?? "",
    allowedRoleIds,
    sessionSecret,
    appOrigin: validateAppOrigin(values.get("APP_ORIGIN") ?? ""),
  };
}
