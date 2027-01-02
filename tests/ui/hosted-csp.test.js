// The hosted portal's content security policy (vercel.json). tests/e2e/hosted-csp.spec.js proves it in real browsers.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { API, IDENTITY, hostedHeaders, parsePolicy } from "../hostedSite.js";

test("every path of the hosted portal gets the same, exact policy", () => {
  const text = hostedHeaders("/")["content-security-policy"];
  expect(parsePolicy(text)).toEqual({
    "default-src": ["'self'"],
    "script-src": ["'self'"],
    "style-src": ["'self'", "https://fonts.googleapis.com"],
    "font-src": ["'self'", "https://fonts.gstatic.com"],
    "img-src": ["'self'"],
    "connect-src": ["'self'", API, IDENTITY],
    "worker-src": ["'self'"],
    "manifest-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'none'"],
    "frame-ancestors": ["'none'"],
    "form-action": ["'self'"],
  });
  for (const path of ["/workforce-finance/claims", "/sw.js", "/assets/index.js"]) expect(hostedHeaders(path)["content-security-policy"]).toBe(text);
});

test("the sources only load what the policy allows", () => {
  const policy = parsePolicy(hostedHeaders("/")["content-security-policy"]);
  const html = readFileSync("index.html", "utf8");
  expect(html).not.toMatch(/<script(?![^>]*\bsrc=)|<style|\sstyle=|\son[a-z]+=/i);
  expect(html).not.toMatch(/(?:src|href)="https?:/i);
  const imports = [...readFileSync("src/styles.css", "utf8").matchAll(/(?:url\(\s*['"]?|@import\s+['"])(https?:\/\/[^/'")]+)/g)].map(match => match[1]);
  for (const origin of imports) expect(policy["style-src"]).toContain(origin);
});
