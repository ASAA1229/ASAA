// The address of every page, so Reload, Back, Forward and bookmarks return to the page a person was on.
import { MODULE_GROUPS } from "./workspaces/registry.js";
import { WF_BASE } from "./workforceFinancePath.js";

const slug = name => name.toLowerCase().replaceAll("&", "and").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const PAGES = new Map(MODULE_GROUPS.flatMap(group => group.items).map(item => [slug(item.name), item.name]));
const inExpenses = path => path === WF_BASE || path.startsWith(`${WF_BASE}/`);

export const pageAddress = name => (name === "Overview" ? "/" : name === "Expenses" ? WF_BASE : `/?page=${slug(name)}`);

/** The page an address belongs to; an unknown one is the overview. */
export const pageAt = ({ path, query }) => (inExpenses(path) ? "Expenses" : PAGES.get(query.get("page")) || "Overview");

// Signing in leaves the portal and comes back to its front door. This keeps the page (its address only) for that moment, in this tab.
const RETURN_KEY = "asaa.return.v1";
export function rememberAddress() {
  const { pathname, search } = window.location;
  const page = pageAt({ path: pathname, query: new URLSearchParams(search) });
  const address = page === "Expenses" ? pathname : pageAddress(page);
  // After a silent sign-in that failed the person is at the front door, while the page they were on is still remembered: keep that one.
  try { if (address !== "/" || !sessionStorage.getItem(RETURN_KEY)) sessionStorage.setItem(RETURN_KEY, address); } catch { /* storage unavailable */ }
}
export function forgetAddress() { try { sessionStorage.removeItem(RETURN_KEY); } catch { /* storage unavailable */ } }
/** The remembered address, once. Only addresses of this portal's own pages are returned. */
export function takeAddress() {
  let saved = null;
  try { saved = sessionStorage.getItem(RETURN_KEY); } catch { /* storage unavailable */ }
  forgetAddress();
  if (!saved || !saved.startsWith("/") || saved.startsWith("//")) return null;
  const { pathname, search } = new URL(saved, window.location.origin);
  const page = pageAt({ path: pathname, query: new URLSearchParams(search) });
  return page === "Expenses" ? pathname : pageAddress(page);
}
