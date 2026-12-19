// The hosted API runs on a free plan that sleeps when idle; the first request after a pause can take 40-90 s while it starts.
// During that time the browser sees a network error (the proxy's reply has no CORS headers) or a 502/503/504.
// These helpers tell that "still starting" case apart from a real failure and wait for /health before retrying.

const WAKE_STATUSES = new Set([0, 502, 503, 504]);
export const WAKE_DELAYS_MS = [2000, 3000, 5000, 8000, 10000];
export const WAKE_MAX_WAIT_MS = 120000;
/** Defaults used by waitForApi; tests shorten them. */
export const wakeSettings = { delays: WAKE_DELAYS_MS, maxWaitMs: WAKE_MAX_WAIT_MS };

/** True when an error from a request looks like the server is asleep or still starting, not a real API answer. */
export function isWakeFailure(error) {
  if (!error) return false;
  if (error.name === "TypeError") return true; // fetch network failure (server unreachable, CORS-less proxy page)
  return WAKE_STATUSES.has(error.status);
}

const pending = new Map();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/**
 * Poll `${base}/health` until it answers OK or maxWaitMs passes. Concurrent callers for the same base share one poll,
 * so a dozen panels loading after a cold start do not each hammer the server.
 * Resolves true when the server is up, false when it did not come up in time.
 */
export function waitForApi(base, { fetchImpl = (...args) => globalThis.fetch(...args), onAttempt, delays = wakeSettings.delays, maxWaitMs = wakeSettings.maxWaitMs, wait = sleep, now = () => Date.now() } = {}) {
  const key = String(base).replace(/\/$/, "");
  if (pending.has(key)) {
    const shared = pending.get(key);
    if (onAttempt) shared.listeners.add(onAttempt);
    return shared.promise;
  }
  const listeners = new Set(onAttempt ? [onAttempt] : []);
  const promise = (async () => {
    const started = now();
    for (let attempt = 1; ; attempt += 1) {
      listeners.forEach(listener => listener(attempt));
      try {
        const response = await fetchImpl(`${key}/health`, { cache: "no-store" });
        if (response.ok) return true;
      } catch { /* still asleep */ }
      const delay = delays[Math.min(attempt - 1, delays.length - 1)];
      if (now() - started + delay > maxWaitMs) return false;
      await wait(delay);
    }
  })().finally(() => pending.delete(key));
  pending.set(key, { promise, listeners });
  return promise;
}

/** Fire-and-forget request that starts a sleeping server early (for example while the user is on the sign-in page). */
export function prewarmApi(base, fetchImpl = (...args) => globalThis.fetch(...args)) {
  try {
    const result = fetchImpl(`${String(base).replace(/\/$/, "")}/health`, { mode: "no-cors", cache: "no-store" });
    if (result && typeof result.catch === "function") result.catch(() => {});
  } catch { /* best effort only */ }
}
