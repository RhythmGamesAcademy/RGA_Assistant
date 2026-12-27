import { createHmac, timingSafeEqual } from "node:crypto";

import type { WebConfig } from "./config.js";

export const SESSION_COOKIE = "rga_session";
export const STATE_COOKIE = "rga_oauth_state";

export type TokenPurpose = "session" | "oauth-state";

const DISCORD_AUTHORIZE_URL = "https://discord.com/oauth2/authorize";
const DISCORD_OAUTH_SCOPE = "identify guilds.members.read";
const HMAC_HEX_PATTERN = /^[0-9a-f]{64}$/;
const EXP_PATTERN = /^\d+$/;

function signHmacHex(input: string, secret: string): string {
  return createHmac("sha256", secret).update(input, "utf8").digest("hex");
}

/**
 * Sign a value with an expiry and purpose:
 * `<base64url(value)>.<exp>.<hmacSha256Hex>`. The HMAC covers the purpose so
 * an OAuth state token cannot be replayed as a session token (or vice versa).
 */
export function signTimed(
  value: string,
  secret: string,
  nowSeconds: number,
  ttlSeconds: number,
  purpose: TokenPurpose,
): string {
  const exp = Math.floor(nowSeconds + ttlSeconds);
  const payload = Buffer.from(value, "utf8").toString("base64url");
  const signingInput = `${purpose}.${payload}.${exp}`;
  return `${payload}.${exp}.${signHmacHex(signingInput, secret)}`;
}

/**
 * Verify a timed token for the expected purpose. Returns the original value,
 * or null when the token is malformed, tampered with, expired, signed with a
 * different secret, or signed for a different purpose.
 */
export function verifyTimed(
  token: string | undefined,
  secret: string,
  nowSeconds: number,
  purpose: TokenPurpose,
): string | null {
  if (typeof token !== "string") {
    return null;
  }
  const parts = token.split(".");
  if (parts.length !== 3) {
    return null;
  }
  const [payload, expRaw, signature] = parts;
  if (!EXP_PATTERN.test(expRaw) || !HMAC_HEX_PATTERN.test(signature)) {
    return null;
  }
  const exp = Number(expRaw);
  if (!Number.isSafeInteger(exp) || nowSeconds >= exp) {
    return null;
  }

  const expected = Buffer.from(
    signHmacHex(`${purpose}.${payload}.${expRaw}`, secret),
    "hex",
  );
  const actual = Buffer.from(signature, "hex");
  if (
    expected.length !== actual.length ||
    !timingSafeEqual(expected, actual)
  ) {
    return null;
  }

  try {
    return Buffer.from(payload, "base64url").toString("utf8");
  } catch {
    return null;
  }
}

/** Build the Discord OAuth2 authorization URL. */
export function buildAuthorizeUrl(config: WebConfig, state: string): string {
  const params: [string, string][] = [
    ["client_id", config.discordClientId],
    ["response_type", "code"],
    ["scope", DISCORD_OAUTH_SCOPE],
    ["redirect_uri", `${config.appOrigin}/auth/callback`],
    ["state", state],
  ];
  const query = params
    .map(
      ([key, value]) =>
        `${encodeURIComponent(key)}=${encodeURIComponent(value)}`,
    )
    .join("&");
  return `${DISCORD_AUTHORIZE_URL}?${query}`;
}

/** Return true when the member has at least one of the allowed roles. */
export function hasAllowedRole(
  memberRoles: string[],
  allowedRoleIds: string[],
): boolean {
  const allowed = new Set(allowedRoleIds);
  return memberRoles.some((roleId) => allowed.has(roleId));
}
