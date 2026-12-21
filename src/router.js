// Minimal path router for workspaces that need bookmarkable, refresh-safe pages (Workforce finance).
// The host rewrites every path to index.html (vercel.json rewrites, netlify.toml redirects, Vite dev fallback), so a
// refresh on /workforce-finance/claims/<id> loads the app and this module restores the same page from the URL.
import { useEffect, useState } from "react";

const EVENT = "asaa:navigate";

export function currentLocation() {
  const { pathname, search } = window.location;
  return { path: pathname.replace(/\/+$/, "") || "/", query: new URLSearchParams(search) };
}

/** Push a new in-app URL (no reload) and notify listeners. */
export function navigate(to, { replace = false } = {}) {
  const target = String(to);
  if (`${window.location.pathname}${window.location.search}` === target) return;
  window.history[replace ? "replaceState" : "pushState"]({}, "", target);
  window.dispatchEvent(new Event(EVENT));
}

/** The current location; re-renders on navigate() and on browser back/forward. */
export function useLocation() {
  const [location, setLocation] = useState(currentLocation);
  useEffect(() => {
    const update = () => setLocation(currentLocation());
    window.addEventListener("popstate", update);
    window.addEventListener(EVENT, update);
    return () => { window.removeEventListener("popstate", update); window.removeEventListener(EVENT, update); };
  }, []);
  return location;
}

/** Click handler for <a href> links that stays inside the app (modifier clicks still open a new tab). */
export function linkTo(to) {
  return event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(to);
  };
}
