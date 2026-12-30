// A short memory of answers to reads, so going back to a page shows it at once and two panels never ask the same thing twice.
// It lives in memory only and belongs to one sign-in: App makes a new one for every access token (so for every user and organization).
//
// Rules:
// - the same read already on its way is shared;
// - an answer is reused only while a page opens (OPENING_MS, for all its panels), and only when it is younger than CACHE_MS. Asking again
//   later on the same page (Refresh, a filter, a reload after saving) always goes to the server;
// - every write empties it, before and after, and an answer that was on its way during a write or a clear is not kept.
export const CACHE_MS = 30000;
export const OPENING_MS = 1000;

export function createApiCache({ maxAgeMs = CACHE_MS, now = () => Date.now() } = {}) {
  let entries = new Map();
  let page = null, opened = 0;
  return {
    /** Name the open page. Calling it again with the same name changes nothing. */
    open(name) { if (name !== page) { page = name; opened = now(); } },
    clear() { entries = new Map(); },
    get size() { return entries.size; },
    read(key, load) {
      const known = entries.get(key);
      if (known?.pending) return known.pending;
      if (known && now() - opened < OPENING_MS && now() - known.at < maxAgeMs) return Promise.resolve(known.value);
      const mine = entries, entry = {};
      mine.set(key, entry);
      entry.pending = load().then(value => { Object.assign(entry, { value, at: now(), pending: null }); return value; },
        error => { if (mine.get(key) === entry) mine.delete(key); throw error; });
      return entry.pending;
    }
  };
}
