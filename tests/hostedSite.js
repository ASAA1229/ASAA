// What the hosted portal (vercel.json) sends and talks to. Used by the policy tests in tests/ui and tests/e2e.
import { readFileSync } from "node:fs";

export const SITE = "https://asaa-seven.vercel.app";
export const API = "https://asaa-api.onrender.com";
export const IDENTITY = "https://dev-w6xjx46hg3jssm5m.us.auth0.com";

const config = JSON.parse(readFileSync("vercel.json", "utf8"));

/** The response headers Vercel adds for a path. Every `source` in vercel.json is a plain regular expression. */
export function hostedHeaders(path) {
  return Object.fromEntries(config.headers.filter(rule => new RegExp(`^${rule.source}$`).test(path))
    .flatMap(rule => rule.headers.map(({ key, value }) => [key.toLowerCase(), value])));
}

/** The content security policy as { directive: [sources] }. */
export function parsePolicy(text) {
  return Object.fromEntries(text.split(";").map(part => part.trim().split(/\s+/)).map(([name, ...sources]) => [name, sources]));
}
export const policyText = policy => Object.entries(policy).map(([name, sources]) => [name, ...sources].join(" ")).join("; ");
