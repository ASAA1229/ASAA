import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Organization invitations: the e-mail link opens the portal with ?invitation=&organization=, which must reach the identity provider.
const AUTHORITY = "https://id.example.test";
let oidc;
beforeEach(async () => {
  vi.stubEnv("VITE_OIDC_AUTHORITY", AUTHORITY); vi.stubEnv("VITE_OIDC_CLIENT_ID", "client-1");
  vi.resetModules();
  oidc = await import("../../src/identity/oidc.js");
  vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => ({ issuer: AUTHORITY, authorization_endpoint: `${AUTHORITY}/authorize`, token_endpoint: `${AUTHORITY}/token`, jwks_uri: `${AUTHORITY}/jwks` }) }));
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); sessionStorage.clear(); window.history.replaceState({}, "", "/"); });

describe("organization invitations", () => {
  it("are read once and removed from the address", () => {
    window.history.replaceState({}, "", "/?invitation=abc&organization=org_1&organization_name=asaa&keep=1");
    expect(oidc.takeInvitation()).toEqual({ invitation: "abc", organization: "org_1" });
    expect(window.location.search).toBe("?keep=1");
    expect(oidc.takeInvitation()).toBeNull();
  });

  it("need both parts", () => {
    window.history.replaceState({}, "", "/?invitation=abc");
    expect(oidc.takeInvitation()).toBeNull();
  });

  it("are passed to the identity provider, and only when there is one", async () => {
    const visited = [];
    const { location } = window;
    vi.stubGlobal("window", new Proxy(window, { get: (target, key) => (key === "location" ? { ...location, href: location.href, assign: url => visited.push(new URL(url)) } : target[key]) }));
    await oidc.startSsoSignIn({ invitation: { invitation: "abc", organization: "org_1" } });
    await oidc.startSsoSignIn();
    expect(visited[0].searchParams.get("invitation")).toBe("abc");
    expect(visited[0].searchParams.get("organization")).toBe("org_1");
    expect(visited[0].searchParams.get("code_challenge_method")).toBe("S256");
    expect(visited[1].searchParams.has("invitation")).toBe(false);
  });
});
