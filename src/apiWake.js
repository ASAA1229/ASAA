// The hosted API runs on a free plan that sleeps when idle; the first request after a pause can take 40-90 s while it starts.
// During that time the browser sees a network error (the proxy's reply has no CORS headers) or a 502/503/504.
// These helpers tell that "still starting" case apart from a real failure and wait for /health before retrying.
//
// Guarantees (regression: the portal used to flood /health while the server slept):
// - one shared poller per API base, however many panels are waiting;
// - bounded exponential backoff (1 s, 2 s, 4 s, 8 s, then every 15 s) and a hard overall limit;
// - every /health probe has its own timeout (AbortController), so a hung connection cannot stall the poller;
// - callers can cancel their wait (AbortSignal, e.g. on unmount); the probe stops once nobody is waiting;
// - after a wake attempt gives up, further waits fail fast for a cooldown instead of starting a new poll, until the user retries.

const WAKE_STATUSES = new Set([0, 502, 503, 504]);
export const WAKE_DELAYS_MS = [1000, 2000, 4000, 8000, 15000];
export const WAKE_MAX_WAIT_MS = 120000;
export const WAKE_ATTEMPT_TIMEOUT_MS = 20000;
export const WAKE_COOLDOWN_MS = 30000;
/** Defaults used by waitForApi; tests shorten them. */
export const wakeSettings = { delays: WAKE_DELAYS_MS, maxWaitMs: WAKE_MAX_WAIT_MS, attemptTimeoutMs: WAKE_ATTEMPT_TIMEOUT_MS, cooldownMs: WAKE_COOLDOWN_MS };

/** True when an error from a request looks like the server is asleep or still starting, not a real API answer. */
export function isWakeFailure(error) {
  if (!error) return false;
  if (error.name === "TypeError") return true; // fetch network failure (server unreachable, CORS-less proxy page)
  return WAKE_STATUSES.has(error.status);
}

const pending = new Map();
const gaveUpAt = new Map();
const keyOf = base => String(base).replace(/\/$/, "");
const sleep = (ms, signal) => new Promise(resolve => {
  const id = setTimeout(resolve, ms);
  signal?.addEventListener("abort", () => { clearTimeout(id); resolve(); }, { once: true });
});

/** Forget a previous "did not start in time" result so the next wait polls again (the user pressed Retry). */
export function resetApiWake(base) {
  if (base === undefined) gaveUpAt.clear();
  else gaveUpAt.delete(keyOf(base));
}

/**
 * Poll `${base}/health` until it answers OK or maxWaitMs passes. Concurrent callers for the same base share one poll,
 * so a dozen panels loading after a cold start do not each hammer the server.
 * Resolves true when the server is up, false when it did not come up in time, the caller's signal aborted, or a recent
 * attempt already gave up (cooldown).
 */
export function waitForApi(base, {
  fetchImpl = (...args) => globalThis.fetch(...args), onAttempt, signal,
  delays = wakeSettings.delays, maxWaitMs = wakeSettings.maxWaitMs, attemptTimeoutMs = wakeSettings.attemptTimeoutMs,
  cooldownMs = wakeSettings.cooldownMs, wait = sleep, now = () => Date.now()
} = {}) {
  const key = keyOf(base);
  if (signal?.aborted) return Promise.resolve(false);
  const failedAt = gaveUpAt.get(key);
  if (failedAt !== undefined && now() - failedAt < cooldownMs) return Promise.resolve(false);

  let shared = pending.get(key);
  const isNew = !shared;
  if (isNew) shared = { listeners: new Set(), waiters: 0, controller: new AbortController() };
  if (onAttempt) shared.listeners.add(onAttempt); // before the first probe so the caller sees attempt 1
  shared.waiters += 1;
  if (isNew) {
    const { controller, listeners } = shared;
    shared.promise = (async () => {
      const started = now();
      for (let attempt = 1; ; attempt += 1) {
        if (controller.signal.aborted) return false;
        listeners.forEach(listener => listener(attempt));
        const probe = new AbortController();
        const stopProbe = () => probe.abort();
        controller.signal.addEventListener("abort", stopProbe, { once: true });
        const timer = setTimeout(stopProbe, attemptTimeoutMs);
        try {
          const response = await fetchImpl(`${key}/health`, { cache: "no-store", signal: probe.signal });
          if (response.ok) return true;
        } catch { /* still asleep, timed out or cancelled */ }
        finally { clearTimeout(timer); controller.signal.removeEventListener("abort", stopProbe); }
        if (controller.signal.aborted) return false;
        const delay = delays[Math.min(attempt - 1, delays.length - 1)];
        if (now() - started + delay > maxWaitMs) { gaveUpAt.set(key, now()); return false; }
        await wait(delay, controller.signal);
      }
    })().then(up => { if (up) gaveUpAt.delete(key); return up; }).finally(() => pending.delete(key));
    pending.set(key, shared);
  }
  const current = shared;
  let detach = () => {};
  const mine = new Promise(resolve => {
    current.promise.then(resolve, () => resolve(false));
    if (signal) {
      const onAbort = () => {
        if (onAttempt) current.listeners.delete(onAttempt);
        current.waiters -= 1;
        if (current.waiters <= 0) current.controller.abort(); // nobody is waiting any more: stop probing
        resolve(false);
      };
      signal.addEventListener("abort", onAbort, { once: true });
      detach = () => signal.removeEventListener("abort", onAbort);
    }
  });
  return mine.finally(() => detach());
}

/** Fire-and-forget request that starts a sleeping server early (for example while the user is on the sign-in page). */
export function prewarmApi(base, fetchImpl = (...args) => globalThis.fetch(...args)) {
  try {
    const result = fetchImpl(`${keyOf(base)}/health`, { mode: "no-cors", cache: "no-store" });
    if (result && typeof result.catch === "function") result.catch(() => {});
  } catch { /* best effort only */ }
}
