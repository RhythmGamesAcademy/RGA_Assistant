import type { WebConfig } from "./config.js";

const DISCORD_API_BASE = "https://discord.com/api/v10";
const TOKEN_URL = `${DISCORD_API_BASE}/oauth2/token`;
const CURRENT_USER_URL = `${DISCORD_API_BASE}/users/@me`;

export interface DiscordUser {
  id: string;
  username: string;
}

/**
 * Safe OAuth error: message contains only a status code or response shape
 * information, never response bodies, tokens, or client secrets.
 */
export class OAuthError extends Error {
  readonly status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "OAuthError";
    this.status = status;
  }
}

type FetchLike = typeof fetch;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function safeFetch(
  fetchImpl: FetchLike,
  url: string,
  init: RequestInit,
  label: string,
): Promise<Response> {
  try {
    return await fetchImpl(url, init);
  } catch (error) {
    if (error instanceof OAuthError) {
      throw error;
    }
    throw new OAuthError(`${label}の通信に失敗しました`);
  }
}

async function parseJson(
  response: Response,
  label: string,
): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new OAuthError(
      `${label}のレスポンスを JSON として解釈できませんでした (HTTP ${response.status})`,
      response.status,
    );
  }
}

/** Exchange an OAuth2 authorization code for an access token. */
export async function exchangeCode(
  code: string,
  config: WebConfig,
  fetchImpl: FetchLike = fetch,
): Promise<string> {
  const basic = Buffer.from(
    `${config.discordClientId}:${config.discordClientSecret}`,
    "utf8",
  ).toString("base64");
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    code,
    redirect_uri: `${config.appOrigin}/auth/callback`,
  }).toString();

  const response = await safeFetch(
    fetchImpl,
    TOKEN_URL,
    {
      method: "POST",
      headers: {
        Authorization: `Basic ${basic}`,
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body,
    },
    "Discord トークン交換",
  );

  if (!response.ok) {
    throw new OAuthError(
      `Discord トークン交換に失敗しました (HTTP ${response.status})`,
      response.status,
    );
  }

  const data = await parseJson(response, "Discord トークン交換");
  if (
    !isRecord(data) ||
    typeof data.access_token !== "string" ||
    data.access_token.length === 0
  ) {
    throw new OAuthError(
      "Discord トークン交換のレスポンス形式が不正です",
      response.status,
    );
  }
  return data.access_token;
}

/** Fetch the current Discord user for an access token. */
export async function fetchCurrentUser(
  accessToken: string,
  fetchImpl: FetchLike = fetch,
): Promise<DiscordUser> {
  const response = await safeFetch(
    fetchImpl,
    CURRENT_USER_URL,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${accessToken}` },
    },
    "Discord ユーザー取得",
  );

  if (!response.ok) {
    throw new OAuthError(
      `Discord ユーザー取得に失敗しました (HTTP ${response.status})`,
      response.status,
    );
  }

  const data = await parseJson(response, "Discord ユーザー取得");
  if (
    !isRecord(data) ||
    typeof data.id !== "string" ||
    data.id.length === 0 ||
    typeof data.username !== "string" ||
    data.username.length === 0
  ) {
    throw new OAuthError(
      "Discord ユーザー取得のレスポンス形式が不正です",
      response.status,
    );
  }
  return { id: data.id, username: data.username };
}

/** Fetch the guild member roles for the current user. */
export async function fetchGuildMemberRoles(
  accessToken: string,
  guildId: string,
  fetchImpl: FetchLike = fetch,
): Promise<string[]> {
  const url = `${DISCORD_API_BASE}/users/@me/guilds/${encodeURIComponent(guildId)}/member`;
  const response = await safeFetch(
    fetchImpl,
    url,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${accessToken}` },
    },
    "Discord メンバー取得",
  );

  if (!response.ok) {
    throw new OAuthError(
      `Discord メンバー取得に失敗しました (HTTP ${response.status})`,
      response.status,
    );
  }

  const data = await parseJson(response, "Discord メンバー取得");
  if (
    !isRecord(data) ||
    !Array.isArray(data.roles) ||
    !data.roles.every((role) => typeof role === "string")
  ) {
    throw new OAuthError(
      "Discord メンバー取得のレスポンス形式が不正です",
      response.status,
    );
  }
  return [...data.roles];
}
