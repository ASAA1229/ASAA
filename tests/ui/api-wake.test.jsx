import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { isWakeFailure, waitForApi, wakeSettings, WAKE_DELAYS_MS, WAKE_MAX_WAIT_MS } from "../../src/apiWake.js";
import { makeToken } from "./helpers.js";

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const proxyPage = status => new Response("<html>Service waking up</html>", { status, headers: { "Content-Type": "text/html" } });

/**
 * Simulates a free-tier host: while `asleep` every request fails like a CORS-less proxy page (TypeError) or a 502,
 * and /health starts answering after `wakeAfter` polls.
 */
function sleepyApi({ wakeAfter = 2, failure = "network", routes = {} } = {}) {
  const state = { asleep: wakeAfter > 0, healthPolls: 0, calls: [] };
  globalThis.fetch = async (url, options = {}) => {
    const path = new URL(url).pathname;
    const method = (options.method || "GET").toUpperCase();
    state.calls.push(`${method} ${path}`);
    if (path === "/health") {
      state.healthPolls += 1;
      if (state.healthPolls >= wakeAfter) state.asleep = false;
      if (state.asleep) { if (failure === "network") throw new TypeError("Failed to fetch"); return proxyPage(502); }
      return json({ status: "ok" });
    }
    if (state.asleep) { if (failure === "network") throw new TypeError("Failed to fetch"); return proxyPage(failure === "503" ? 503 : 502); }
    const route = routes[`${method} ${path}`];
    return route === undefined ? json({ detail: "Not found" }, 404) : json(route);
  };
  return state;
}

async function connectWith(claims) {
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken(claims));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
}

beforeEach(() => { wakeSettings.delays = [5]; wakeSettings.maxWaitMs = 8000; });
afterEach(() => { wakeSettings.delays = WAKE_DELAYS_MS; wakeSettings.maxWaitMs = WAKE_MAX_WAIT_MS; });

describe("waking a sleeping hosted API", () => {
  it("classifies proxy and network failures as wake failures, real API answers as not", () => {
    expect(isWakeFailure(new TypeError("Failed to fetch"))).toBe(true);
    for (const status of [0, 502, 503, 504]) expect(isWakeFailure({ status })).toBe(true);
    for (const status of [400, 401, 403, 404, 409, 500]) expect(isWakeFailure({ status })).toBe(false);
    expect(isWakeFailure(null)).toBe(false);
  });

  it("polls /health until the server answers, sharing one poll between concurrent callers", async () => {
    let polls = 0;
    const fetchImpl = async () => { polls += 1; if (polls < 3) throw new TypeError("down"); return json({ status: "ok" }); };
    const attempts = [];
    const [a, b] = await Promise.all([
      waitForApi("https://api.example.test/", { fetchImpl, delays: [1], onAttempt: n => attempts.push(n) }),
      waitForApi("https://api.example.test", { fetchImpl, delays: [1] }),
    ]);
    expect(a).toBe(true); expect(b).toBe(true);
    expect(polls).toBe(3);
    expect(attempts).toEqual([1, 2, 3]);
  });

  it("gives up after the maximum wait", async () => {
    let clock = 0;
    const result = await waitForApi("https://down.example.test", {
      fetchImpl: async () => proxyPage(503), delays: [1000], maxWaitMs: 3500,
      wait: async ms => { clock += ms; }, now: () => clock,
    });
    expect(result).toBe(false);
    expect(clock).toBeLessThanOrEqual(3500);
  });

  it("shows a waking state and connects once the server is up, instead of failing", async () => {
    const api = sleepyApi({ wakeAfter: 3, routes: { "GET /api/v1/me": { subject: "u1", organization_id: "org-a", permissions: [] } } });
    await connectWith({ sub: "u1", name: "Asha Rao", permissions: [] });
    expect(await screen.findByText("API connected", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(api.healthPolls).toBeGreaterThanOrEqual(3);
    expect(api.calls.filter(c => c === "GET /api/v1/me")).toHaveLength(2);
    expect(screen.queryByText(/could not be reached/)).not.toBeInTheDocument();
  });

  it("treats a non-JSON 503 from the host proxy as waking too", async () => {
    sleepyApi({ wakeAfter: 2, failure: "503", routes: { "GET /api/v1/me": { subject: "u1", permissions: [] } } });
    await connectWith({ sub: "u1", permissions: [] });
    expect(await screen.findByText("API connected", {}, { timeout: 10000 })).toBeInTheDocument();
  });

  it("offers Retry when the server does not wake in time, and Retry connects later", async () => {
    wakeSettings.maxWaitMs = 300;
    const api = sleepyApi({ wakeAfter: 1000, routes: { "GET /api/v1/me": { subject: "u1", permissions: [] } } });
    await connectWith({ sub: "u1", permissions: [] });
    expect(await screen.findByText(/did not start in time/)).toBeInTheDocument();
    expect(screen.getByText("Not connected")).toBeInTheDocument();
    api.asleep = false; api.healthPolls = 1000;
    await userEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("API connected", {}, { timeout: 10000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/did not start in time/)).not.toBeInTheDocument());
  });

  it("shows the API's own 503 detail instead of treating it as a cold start", async () => {
    globalThis.fetch = async url => new URL(url).pathname === "/api/v1/me"
      ? json({ detail: "Token verification is not configured" }, 503) : json({ detail: "Not found" }, 404);
    await connectWith({ sub: "u1", permissions: [] });
    expect(await screen.findByText("Token verification is not configured")).toBeInTheDocument();
  });
});

describe("signed-in identity is the account's, not a hard-coded persona", () => {
  it("shows the account name, initials and organization from verified claims and /api/v1/me", async () => {
    sleepyApi({ wakeAfter: 0, routes: { "GET /api/v1/me": { subject: "auth0|abc", organization_id: "org-a", permissions: [] } } });
    await connectWith({ sub: "auth0|abc", name: "Asha Rao", email: "asha@example.test", permissions: [] });
    await screen.findByText("API connected", {}, { timeout: 10000 });
    expect(screen.getAllByText("Asha Rao").length).toBeGreaterThan(0);
    expect(screen.getAllByText("AR").length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/, Asha\.$/);
    expect(screen.queryByText("ASAA Administrator")).not.toBeInTheDocument();
    expect(screen.queryByText(/Founder Â· CEO Â· Director/)).not.toBeInTheDocument();
  });

  it("keeps nothing about the account in browser storage", async () => {
    sleepyApi({ wakeAfter: 0, routes: { "GET /api/v1/me": { subject: "u1", permissions: [] } } });
    await connectWith({ sub: "u1", name: "Asha Rao", permissions: [] });
    await screen.findByText("API connected", {}, { timeout: 10000 });
    expect(localStorage.length).toBe(0);
    for (let i = 0; i < sessionStorage.length; i += 1) expect(sessionStorage.getItem(sessionStorage.key(i))).not.toMatch(/Asha|^ey/);
  });
});
