// The production build served with exactly the headers of vercel.json, built with the hosted addresses, in a real browser:
// nothing the portal does may break its content security policy. The identity provider and the fonts are stand-ins at their
// real addresses and the API address is answered by the local API, so nothing external is contacted.
// CSP_LIVE=1 (by hand) lets the real font host and identity provider answer instead, up to the real sign-in page.
import { execFileSync } from "node:child_process";
import { createSign, generateKeyPairSync } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join } from "node:path";
import { test, expect } from "@playwright/test";
import { API, IDENTITY, SITE, hostedHeaders, parsePolicy, policyText } from "../hostedSite.js";

const LOCAL_API = "http://127.0.0.1:8765";
const LIVE = process.env.CSP_LIVE === "1";
const DIST = ".e2e/hosted-dist";
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json" };
const CLIENT_ID = "hosted-csp-test";

let server, origin;
let override = null; // a changed policy, for the tests that prove a missing permission is noticed

test.beforeAll(async () => {
  execFileSync(process.execPath, ["node_modules/vite/bin/vite.js", "build", "--outDir", DIST, "--emptyOutDir", "--logLevel", "error"], {
    env: { ...process.env, VITE_API_BASE_URL: API, VITE_OIDC_AUTHORITY: IDENTITY, VITE_OIDC_CLIENT_ID: process.env.CSP_LIVE_CLIENT_ID || CLIENT_ID, VITE_OIDC_REDIRECT_URI: SITE },
  });
  server = createServer((req, res) => {
    const path = new URL(req.url, "http://localhost").pathname;
    const wanted = join(DIST, path);
    const file = !path.includes("..") && existsSync(wanted) && statSync(wanted).isFile() ? wanted : join(DIST, "index.html");
    const headers = { ...hostedHeaders(path), "content-type": TYPES[extname(file)] || "application/octet-stream" };
    if (override) headers["content-security-policy"] = override;
    res.writeHead(200, headers).end(readFileSync(file));
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  origin = `http://127.0.0.1:${server.address().port}`;
});
test.afterAll(() => new Promise(resolve => { server.closeAllConnections(); server.close(resolve); }));
test.afterEach(() => { override = null; });

/** Collects every violation the browser reports, in every document of the page. */
async function watch(page) {
  const violations = [];
  await page.exposeBinding("reportViolation", (_source, text) => violations.push(text));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation",
    event => window.reportViolation(`${event.effectiveDirective} ${event.blockedURI}`)));
  return violations;
}

const { publicKey, privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const part = value => Buffer.from(JSON.stringify(value)).toString("base64url");
function idToken(nonce) {
  const now = Math.floor(Date.now() / 1000);
  const body = `${part({ alg: "RS256", kid: "k1" })}.${part({ iss: `${IDENTITY}/`, aud: CLIENT_ID, sub: "csp", name: "Policy Check", iat: now, exp: now + 300, nonce })}`;
  return `${body}.${createSign("RSA-SHA256").update(body).sign(privateKey, "base64url")}`;
}

/** Stand-ins at the real addresses. Returns the authorization requests the portal made. */
async function standIns(page) {
  const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
  const authorizations = [];
  let nonce = "";
  await page.route(`${API}/**`, async route => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    const response = await route.fetch({ url: route.request().url().replace(API, LOCAL_API) });
    return route.fulfill({ response, headers: { ...response.headers(), ...cors } });
  });
  if (LIVE) return authorizations;
  await page.route("https://fonts.googleapis.com/**", route => route.fulfill({ contentType: "text/css",
    body: "@font-face { font-family: 'DM Sans'; src: url(https://fonts.gstatic.com/s/stand-in.woff2) format('woff2'); }" }));
  await page.route("https://fonts.gstatic.com/**", route => route.fulfill({ contentType: "font/woff2", headers: cors, body: "" }));
  await page.route(`${IDENTITY}/**`, route => {
    const url = new URL(route.request().url());
    const json = body => route.fulfill({ contentType: "application/json", headers: cors, body: JSON.stringify(body) });
    if (url.pathname === "/.well-known/openid-configuration") return json({ issuer: `${IDENTITY}/`, authorization_endpoint: `${IDENTITY}/authorize`, token_endpoint: `${IDENTITY}/oauth/token`, jwks_uri: `${IDENTITY}/.well-known/jwks.json` });
    if (url.pathname === "/.well-known/jwks.json") return json({ keys: [{ ...publicKey.export({ format: "jwk" }), kid: "k1", use: "sig", alg: "RS256" }] });
    if (url.pathname === "/oauth/token") return json({ token_type: "Bearer", id_token: idToken(nonce), access_token: JSON.parse(readFileSync(".e2e/tokens.json", "utf8")).admin });
    authorizations.push(url);
    nonce = url.searchParams.get("nonce");
    // The provider sends the person back to the hosted address; here that is the local copy.
    const back = `${origin}/?code=c1&state=${encodeURIComponent(url.searchParams.get("state"))}`;
    return route.fulfill({ contentType: "text/html", body: `<title>Identity provider</title><script>location.replace(${JSON.stringify(back)})</script>` });
  });
  return authorizations;
}

const signInButton = page => page.getByRole("button", { name: /Sign in with SSO/ });

test.describe("hosted content security policy", () => {
  // The service worker has its own test: requests it handles would bypass the stand-ins.
  test.use({ serviceWorkers: "block" });

  test("sign-in, token call, silent sign-in after a reload, and the pages behind it", async ({ page }) => {
    test.skip(LIVE, "needs the stand-in identity provider");
    const violations = await watch(page);
    const authorizations = await standIns(page);
    const fontFile = page.waitForRequest("https://fonts.gstatic.com/**");
    await page.goto(origin);
    await fontFile;
    await signInButton(page).click();
    await expect(page.getByText("API connected")).toBeVisible();
    expect(authorizations[0].searchParams.get("redirect_uri")).toBe(SITE);

    await page.reload();
    await expect(page.getByText("API connected")).toBeVisible();
    expect(authorizations[1].searchParams.get("prompt")).toBe("none");

    // Every page in the menu, whatever it is called.
    const pages = page.locator("nav").getByRole("button");
    const count = await pages.count();
    expect(count).toBeGreaterThan(20);
    for (let index = 0; index < count; index += 1) {
      await pages.nth(index).click();
      await expect(page.locator("#main-content").getByRole("heading").first()).toBeVisible();
    }
    await page.waitForLoadState("networkidle");
    expect(violations).toEqual([]);
  });

  test("the real identity provider shows its sign-in page", async ({ page }) => {
    test.skip(!LIVE, "only by hand, with CSP_LIVE=1 and CSP_LIVE_CLIENT_ID");
    const violations = await watch(page);
    await standIns(page);
    await page.goto(origin);
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => [...document.fonts].filter(font => font.status === "loaded").length)).toBeGreaterThan(0);
    await signInButton(page).click();
    await page.waitForURL(url => url.origin === IDENTITY && url.pathname.startsWith("/u/login"));
    await expect(page.locator("input[name=username], input[name=email]").first()).toBeVisible();
    expect(violations).toEqual([]);
  });

  for (const [directive, source, expected] of [
    ["script-src", "'self'", "script-src-elem"],
    ["style-src", "https://fonts.googleapis.com", "style-src-elem"],
    ["font-src", "https://fonts.gstatic.com", "font-src"],
    ["connect-src", API, "connect-src"],
    ["connect-src", IDENTITY, "connect-src"],
  ]) {
    test(`a policy without ${source} in ${directive} is noticed`, async ({ page }) => {
      test.skip(LIVE, "needs the stand-ins");
      const policy = parsePolicy(hostedHeaders("/")["content-security-policy"]);
      policy[directive] = policy[directive].filter(value => value !== source);
      override = policyText(policy);
      const violations = await watch(page);
      await standIns(page);
      await page.goto(origin);
      if (source === IDENTITY) await signInButton(page).click();
      await expect.poll(() => violations.join("\n")).toContain(`${expected} ${source === "'self'" ? origin : source}`);
    });
  }
});

test("the service worker and the manifest load under the hosted policy", async ({ page }) => {
  test.skip(LIVE, "needs the stand-ins");
  const violations = await watch(page);
  await standIns(page);
  await page.goto(origin);
  expect(await page.evaluate(async () => (await navigator.serviceWorker.ready).active.scriptURL)).toBe(`${origin}/sw.js`);
  expect(await page.evaluate(async () => (await fetch(document.querySelector("link[rel=manifest]").href)).ok)).toBe(true);
  await expect(signInButton(page)).toBeVisible();
  expect(violations).toEqual([]);
});
