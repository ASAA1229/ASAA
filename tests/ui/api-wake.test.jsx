import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { isWakeFailure, prewarmApi, resetApiWake, waitForApi, wakeSettings, WAKE_COOLDOWN_MS, WAKE_DELAYS_MS, WAKE_MAX_WAIT_MS } from "../../src/apiWake.js";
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

beforeEach(() => { resetApiWake(); wakeSettings.delays = [5]; wakeSettings.maxWaitMs = 8000; wakeSettings.cooldownMs = WAKE_COOLDOWN_MS; });
afterEach(() => { resetApiWake(); wakeSettings.delays = WAKE_DELAYS_MS; wakeSettings.maxWaitMs = WAKE_MAX_WAIT_MS; wakeSettings.cooldownMs = WAKE_COOLDOWN_MS; });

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

  it("backs off exponentially and stays within the overall limit", async () => {
    let clock = 0; const waits = [];
    const result = await waitForApi("https://backoff.example.test", {
      fetchImpl: async () => proxyPage(502), delays: WAKE_DELAYS_MS, maxWaitMs: 40000,
      wait: async ms => { waits.push(ms); clock += ms; }, now: () => clock,
    });
    expect(result).toBe(false);
    expect(WAKE_DELAYS_MS).toEqual([1000, 2000, 4000, 8000, 15000]);
    expect(waits).toEqual([1000, 2000, 4000, 8000, 15000]);
    expect(clock).toBeLessThanOrEqual(40000);
  });

  it("after giving up, fails fast for the cooldown instead of polling again, until reset", async () => {
    let polls = 0; let clock = 0;
    const fetchImpl = async () => { polls += 1; throw new TypeError("down"); };
    const options = { fetchImpl, delays: [1000], maxWaitMs: 2500, cooldownMs: 30000, wait: async ms => { clock += ms; }, now: () => clock };
    expect(await waitForApi("https://cool.example.test", options)).toBe(false);
    const afterFirst = polls;
    expect(await waitForApi("https://cool.example.test", options)).toBe(false);
    expect(polls).toBe(afterFirst);
    clock += 30001;
    expect(await waitForApi("https://cool.example.test", options)).toBe(false);
    expect(polls).toBeGreaterThan(afterFirst);
    resetApiWake("https://cool.example.test");
    const resumed = polls;
    expect(await waitForApi("https://cool.example.test", { ...options, fetchImpl: async () => { polls += 1; return json({ status: "ok" }); } })).toBe(true);
    expect(polls).toBe(resumed + 1);
  });

  it("times out a hung /health probe and tries again", async () => {
    let probes = 0;
    const fetchImpl = (url, { signal }) => {
      probes += 1;
      if (probes > 1) return Promise.resolve(json({ status: "ok" }));
      return new Promise((resolve, reject) => signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
    };
    expect(await waitForApi("https://hung.example.test", { fetchImpl, delays: [1], attemptTimeoutMs: 20 })).toBe(true);
    expect(probes).toBe(2);
  });

  it("stops probing once every waiting caller has cancelled", async () => {
    const signals = [];
    const fetchImpl = (url, { signal }) => { signals.push(signal); return Promise.reject(new TypeError("down")); };
    const controller = new AbortController();
    const waiting = waitForApi("https://cancel.example.test", { fetchImpl, delays: [10000], maxWaitMs: 60000, signal: controller.signal });
    await new Promise(resolve => setTimeout(resolve, 5));
    controller.abort();
    expect(await waiting).toBe(false);
    const probes = signals.length;
    await new Promise(resolve => setTimeout(resolve, 30));
    expect(signals.length).toBe(probes);
    expect(await waitForApi("https://cancel.example.test", { fetchImpl: async () => json({ status: "ok" }), delays: [1] })).toBe(true);
  });

  it("does not restart the /health poll when the app re-renders after giving up (regression: console flood)", async () => {
    wakeSettings.maxWaitMs = 60; wakeSettings.cooldownMs = 60000;
    const api = sleepyApi({ wakeAfter: 1e9 });
    await connectWith({ sub: "u1", permissions: ["expense:claim:read", "expense:policy:read"] });
    expect(await screen.findByText(/did not start in time/, {}, { timeout: 10000 })).toBeInTheDocument();
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: /^Expenses/ }));
    await waitFor(() => expect(api.calls.some(c => c.startsWith("GET /api/v1/workforce-finance/expenses"))).toBe(true));
    await new Promise(resolve => setTimeout(resolve, 150));
    const polls = api.healthPolls;
    const requests = api.calls.length;
    const search = screen.getByPlaceholderText("Find a module…");
    for (const ch of "expens") await userEvent.type(search, ch); // each keystroke re-renders App
    await new Promise(resolve => setTimeout(resolve, 200));
    expect(api.healthPolls).toBe(polls);
    expect(api.calls.length).toBe(requests); // panels do not re-fire their requests on an unrelated re-render
    expect(polls).toBeLessThan(30);
  });

  it("shows the API's own 503 detail instead of treating it as a cold start", async () => {
    globalThis.fetch = async url => new URL(url).pathname === "/api/v1/me"
      ? json({ detail: "Token verification is not configured" }, 503) : json({ detail: "Not found" }, 404);
    await connectWith({ sub: "u1", permissions: [] });
    expect(await screen.findByText("Token verification is not configured")).toBeInTheDocument();
  });
});

describe("signed-in identity is the account's, not a hard-coded persona", () => {
  it("shows the account name and e-mail from verified claims and /api/v1/me", async () => {
    sleepyApi({ wakeAfter: 0, routes: { "GET /api/v1/me": { subject: "auth0|abc", organization_id: "org-a", permissions: [] } } });
    await connectWith({ sub: "auth0|abc", name: "Asha Rao", email: "asha@example.test", permissions: [] });
    await screen.findByText("API connected", {}, { timeout: 10000 });
    fireEvent.click(screen.getByRole("button", { name: "Settings and account" }));
    expect(screen.getByText("Asha Rao")).toBeInTheDocument();
    expect(screen.getByText("asha@example.test")).toBeInTheDocument();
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

describe("early wake request", () => {
  it("is a normal CORS request, because the API's same-origin resource policy blocks no-cors responses", () => {
    const calls = [];
    prewarmApi("https://api.example.test/", (url, options) => { calls.push([url, options]); return Promise.reject(new TypeError("asleep")); });
    expect(calls).toEqual([["https://api.example.test/health", { cache: "no-store" }]]);
  });

  it("labels the sign-in fields for assistive technology", () => {
    sleepyApi({ wakeAfter: 0 });
    render(<App />);
    for (const name of ["API endpoint", "Identity access token", "Find a module"]) expect(screen.getByRole("textbox", { name })).toBeTruthy();
  });
});
