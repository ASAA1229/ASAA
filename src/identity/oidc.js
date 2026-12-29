const AUTHORITY = (import.meta.env.VITE_OIDC_AUTHORITY || "").replace(/\/$/, "");
const CLIENT_ID = import.meta.env.VITE_OIDC_CLIENT_ID || "";
const REDIRECT_URI = import.meta.env.VITE_OIDC_REDIRECT_URI || window.location.origin;
const SCOPE = import.meta.env.VITE_OIDC_SCOPES || "openid profile email";
import { assertHttps } from "./urlPolicy.js";

const TRANSACTION_KEY = "asaa.oidc.transaction.v1";
// Marks that this tab signed in through SSO. It holds no token: after a reload the portal asks the identity provider for a fresh
// token without a login screen (prompt=none), which succeeds only while the provider's own session (already MFA-verified) is alive.
const SESSION_HINT_KEY = "asaa.oidc.session.v1";
const SILENT_ERRORS = new Set(["login_required", "interaction_required", "consent_required", "account_selection_required"]);

function readHint() { try { return sessionStorage.getItem(SESSION_HINT_KEY) === "1"; } catch { return false; } }
function writeHint(on) { try { if (on) sessionStorage.setItem(SESSION_HINT_KEY, "1"); else sessionStorage.removeItem(SESSION_HINT_KEY); } catch { /* storage unavailable */ } }

// True when the previous page in this tab had an SSO session and the URL is not itself an SSO callback.
export function shouldResumeSso() {
  if (!isSsoConfigured || !readHint()) return false;
  const params = new URL(window.location.href).searchParams;
  return !params.has("code") && !params.has("error");
}

/** Read an organization invitation from the address (the link in the invitation e-mail) and remove it, so it is used once. */
export function takeInvitation() {
  const url = new URL(window.location.href);
  const invitation = url.searchParams.get("invitation");
  const organization = url.searchParams.get("organization");
  if (!invitation || !organization) return null;
  for (const name of ["invitation", "organization", "organization_name"]) url.searchParams.delete(name);
  window.history.replaceState({}, document.title, url.pathname + url.search + url.hash);
  return { invitation, organization };
}

// Display profile from the last verified ID token. Held in memory only, like the access token.
let ssoProfile = null;
export function getSsoProfile() { return ssoProfile; }

export function clearSsoSession() { writeHint(false); ssoProfile = null; }

function decodeBase64Url(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(normalized + "=".repeat((4 - normalized.length % 4) % 4)), char => char.charCodeAt(0));
}
function decodeJsonPart(value) { return JSON.parse(new TextDecoder().decode(decodeBase64Url(value))); }
async function verifyIdToken(idToken, transaction) {
  if (!idToken || !transaction.jwksUri) throw new Error("The identity provider did not return a verifiable ID token.");
  const parts = idToken.split(".");
  if (parts.length !== 3) throw new Error("The identity provider returned a malformed ID token.");
  const header = decodeJsonPart(parts[0]); const claims = decodeJsonPart(parts[1]);
  if (header.alg !== "RS256" || !header.kid) throw new Error("The ID token signing algorithm or key identifier is unsupported.");
  const response = await fetch(transaction.jwksUri); if (!response.ok) throw new Error("The identity provider signing keys could not be loaded.");
  const jwks = await response.json();
  const jwk = (jwks.keys || []).find(key => key.kid === header.kid && key.kty === "RSA" && (!key.use || key.use === "sig") && (!key.alg || key.alg === "RS256"));
  if (!jwk) throw new Error("The ID token signing key was not found in the provider JWKS.");
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const valid = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, decodeBase64Url(parts[2]), new TextEncoder().encode(parts[0] + "." + parts[1]));
  const now = Math.floor(Date.now() / 1000); const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  const authorizedPartyValid = audiences.length <= 1 || claims.azp === CLIENT_ID;
  if (!valid || claims.iss !== transaction.issuer || !audiences.includes(CLIENT_ID) || !authorizedPartyValid ||
      !Number.isFinite(claims.exp) || claims.exp <= now || !Number.isFinite(claims.iat) || claims.iat > now + 60 ||
      (Number.isFinite(claims.nbf) && claims.nbf > now + 60) || claims.nonce !== transaction.nonce || !claims.sub) {
    throw new Error("The identity provider ID token failed signature, issuer, audience, time or nonce validation.");
  }
  return claims;
}


function randomString(bytes = 32) {
  const value = new Uint8Array(bytes);
  crypto.getRandomValues(value);
  return btoa(String.fromCharCode(...value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function challenge(verifier) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return btoa(String.fromCharCode(...new Uint8Array(digest))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function discovery() {
  if (!AUTHORITY || !CLIENT_ID) throw new Error("SSO is not configured. Set the OIDC authority and public client ID.");
  assertHttps(AUTHORITY, "OIDC authority");
  const response = await fetch(AUTHORITY + "/.well-known/openid-configuration");
  if (!response.ok) throw new Error("The identity provider discovery endpoint is unavailable.");
  const metadata = await response.json();
  if (!metadata.authorization_endpoint || !metadata.token_endpoint || !metadata.jwks_uri || String(metadata.issuer || "").replace(/\/$/, "") !== AUTHORITY) throw new Error("The identity provider metadata is incomplete or its issuer does not match the configured authority.");
  assertHttps(metadata.authorization_endpoint, "OIDC authorization endpoint");
  assertHttps(metadata.token_endpoint, "OIDC token endpoint");
  assertHttps(metadata.jwks_uri, "OIDC JWKS endpoint");
  return metadata;
}

export const isSsoConfigured = Boolean(AUTHORITY && CLIENT_ID);

export async function startSsoSignIn({ silent = false, invitation = null } = {}) {
  const metadata = await discovery();
  const state = randomString();
  const nonce = randomString();
  const verifier = randomString(48);
  const codeChallenge = await challenge(verifier);
  sessionStorage.setItem(TRANSACTION_KEY, JSON.stringify({
    state, nonce, verifier, tokenEndpoint: metadata.token_endpoint, jwksUri: metadata.jwks_uri,
    issuer: metadata.issuer, redirectUri: REDIRECT_URI, createdAt: Date.now(), silent
  }));
  // The hint is set again only after a verified token exchange, so a failed silent attempt can never loop.
  writeHint(false);
  const url = new URL(metadata.authorization_endpoint);
  url.searchParams.set("client_id", CLIENT_ID);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("redirect_uri", REDIRECT_URI);
  url.searchParams.set("scope", SCOPE);
  url.searchParams.set("state", state);
  url.searchParams.set("nonce", nonce);
  url.searchParams.set("code_challenge", codeChallenge);
  url.searchParams.set("code_challenge_method", "S256");
  if (silent) url.searchParams.set("prompt", "none");
  if (invitation) {
    url.searchParams.set("invitation", invitation.invitation);
    url.searchParams.set("organization", invitation.organization);
  }
  window.location.assign(url.toString());
}

export async function completeSsoSignIn() {
  const current = new URL(window.location.href);
  const code = current.searchParams.get("code");
  const returnedState = current.searchParams.get("state");
  const providerError = current.searchParams.get("error");
  if (!code && !providerError) return null;
  window.history.replaceState({}, document.title, current.pathname + current.hash);
  const raw = sessionStorage.getItem(TRANSACTION_KEY);
  sessionStorage.removeItem(TRANSACTION_KEY);
  const transaction = raw ? JSON.parse(raw) : null;
  // The provider session has ended: a silent resume quietly falls back to the normal sign-in screen.
  if (providerError && transaction?.silent && SILENT_ERRORS.has(providerError)) return null;
  if (providerError) throw new Error(current.searchParams.get("error_description") || providerError);
  if (!transaction) throw new Error("The sign-in transaction is missing or expired. Start sign-in again.");
  if (!returnedState || returnedState !== transaction.state || Date.now() - transaction.createdAt > 10 * 60 * 1000) {
    throw new Error("The sign-in state is invalid or expired. Start sign-in again.");
  }
  const body = new URLSearchParams({
    grant_type: "authorization_code", client_id: CLIENT_ID, code,
    redirect_uri: transaction.redirectUri, code_verifier: transaction.verifier
  });
  const response = await fetch(transaction.tokenEndpoint, {
    method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body
  });
  if (!response.ok) throw new Error("The identity provider rejected the authorization-code exchange.");
  const result = await response.json();
  if (!result.access_token || result.token_type?.toLowerCase() !== "bearer") throw new Error("The identity provider did not return a bearer access token.");
  const idClaims = await verifyIdToken(result.id_token, transaction);
  ssoProfile = { sub: idClaims.sub, name: idClaims.name || "", email: idClaims.email || "" };
  writeHint(true);
  return result.access_token;
}
