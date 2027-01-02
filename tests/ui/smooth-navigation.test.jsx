import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../../src/App.jsx";
import { createApiCache } from "../../src/apiCache.js";
import { PageBoundary, PageGate, createChunk } from "../../src/lazyPages.jsx";
import { slideIn } from "../../src/motion.js";
import { pageAddress, pageAt, rememberAddress, takeAddress } from "../../src/pageUrl.js";
import { MODULE_GROUPS } from "../../src/workspaces/registry.js";
import { axeViolations, makeToken, mockApi, respond } from "./helpers.js";

const permissions = ["hr:employee:read", "hr:employee:write", "supplier:read", "supplier:write"];
const person = (id, name) => ({ id, first_name: name, last_name: "Test", employment_type: "Employee", status: "Active" });
const routes = (extra = {}) => ({ "GET /health": { status: "ok" }, "GET /api/v1/me": { subject: "u1", organization_id: "org-a", permissions },
  "GET /api/v1/hr/employees": [person("e1", "Asha")], "GET /api/v1/ap/suppliers": [], ...extra });
const token = (sub, org = "org-a") => makeToken({ sub, name: sub, org_id: org, permissions });
async function connect(value) {
  const box = await screen.findByPlaceholderText(/Paste a development access token/);
  fireEvent.change(box, { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
}
const menuEntry = name => within(document.querySelector("nav")).getByRole("button", { name });
const open = async name => { fireEvent.click(menuEntry(name)); await waitFor(() => expect(menuEntry(name)).toHaveAttribute("aria-current", "page")); };
const count = (calls, path, method = "GET") => calls.filter(call => call.path === path && call.method === method).length;
const EMPLOYEES = "/api/v1/hr/employees";

describe("the short memory for reads", () => {
  it("shares a read on its way, reuses it on another page visit and forgets it with age", async () => {
    let time = 0;
    const cache = createApiCache({ maxAgeMs: 30000, now: () => time }), load = vi.fn(async () => load.mock.calls.length);
    cache.open("a");
    expect(await Promise.all([cache.read("k", load), cache.read("k", load)])).toEqual([1, 1]);
    expect(await cache.read("k", load)).toBe(1); // a second panel of the page that is opening
    time = 5000;
    expect(await cache.read("k", load)).toBe(2); // asked again on the same page: a real reload
    cache.open("b");
    expect(await cache.read("k", load)).toBe(2);
    time = 40000; cache.open("c");
    expect(await cache.read("k", load)).toBe(3);
  });

  it("keeps neither a failure nor an answer that was on its way when it was emptied", async () => {
    const cache = createApiCache();
    cache.open("a");
    await expect(cache.read("k", async () => { throw new Error("no"); })).rejects.toThrow("no");
    expect(cache.size).toBe(0);
    let answer;
    const old = cache.read("k", () => new Promise(resolve => { answer = resolve; }));
    cache.clear(); answer("old");
    expect(await old).toBe("old");
    cache.open("b");
    expect(await cache.read("k", async () => "new")).toBe("new");
  });

  it("answers a quick return to a page, and Refresh asks the server for everything on the page", async () => {
    const calls = mockApi(routes());
    render(<App />); await connect(token("u1"));
    await open("People directory"); await screen.findByText("Asha Test");
    await open("Overview"); await open("People directory"); await screen.findByText("Asha Test");
    expect(count(calls, EMPLOYEES)).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(screen.getByText("Asha Test")).toBeInTheDocument(); // the records stay while the new ones load
    await waitFor(() => expect(count(calls, EMPLOYEES)).toBe(2));
  });

  it("is emptied by a change", async () => {
    const calls = mockApi(routes({ "POST /api/v1/ap/suppliers": { id: "s1", legal_name: "New" } }));
    render(<App />); await connect(token("u1"));
    await open("People directory"); await screen.findByText("Asha Test");
    await open("Overview");
    fireEvent.click(screen.getByRole("button", { name: "Add supplier" }));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("Supplier legal name"), { target: { value: "New" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save record" }));
    await screen.findByText("Record created successfully.");
    await open("People directory"); await screen.findByText("Asha Test");
    expect(count(calls, EMPLOYEES)).toBe(2);
  });

  it("never shows a person the answers of the one before, after sign-out or with another organization", async () => {
    let name = "Asha";
    const calls = mockApi(routes({ [`GET ${EMPLOYEES}`]: () => [person("e1", name)] }));
    render(<App />); await connect(token("u1"));
    await open("People directory"); await screen.findByText("Asha Test");
    await userEvent.click(screen.getByRole("button", { name: "Settings and account" }));
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(window.location.search).toBe("");
    name = "Bela";
    await connect(token("u2", "org-b"));
    await open("People directory");
    expect(await screen.findByText("Bela Test")).toBeInTheDocument();
    expect(screen.queryByText("Asha Test")).toBeNull();
    expect(count(calls, EMPLOYEES)).toBe(2);
  });
});

describe("an answer that arrives after the account changed", () => {
  const signOut = async () => { fireEvent.click(screen.getByRole("button", { name: "Settings and account" })); fireEvent.click(await screen.findByRole("button", { name: "Sign out" })); };
  /** Hold back the answers to one person's calls; `release` lets them arrive. */
  function holdBack(value, paths) {
    const quick = globalThis.fetch, waiting = [];
    globalThis.fetch = (url, options) => (options?.headers?.Authorization === `Bearer ${value}` && paths.includes(new URL(url).pathname)
      ? new Promise(resolve => { waiting.push(() => resolve(quick(url, options))); }) : quick(url, options));
    return { waiting, release: () => act(async () => { waiting.splice(0).forEach(answer => answer()); await new Promise(resolve => setTimeout(resolve, 20)); }) };
  }
  const start = async value => {
    fireEvent.change(await screen.findByPlaceholderText(/Paste a development access token/), { target: { value } });
    fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  };
  const supplier = name => [{ id: name, legal_name: name, status: "Active" }];

  it.each([["the account", "/api/v1/me"], ["the lists", "/api/v1/ap/suppliers"]])("is ignored for %s", async (_, path) => {
    let whose = "first";
    mockApi(routes({ "GET /api/v1/me": () => ({ subject: whose, organization_id: `org-${whose}`, permissions }), "GET /api/v1/ap/suppliers": () => supplier(`Supplier of ${whose}`) }));
    const first = makeToken({ sub: "u1", permissions }), held = holdBack(first, [path]);
    render(<App />); await start(first);
    await waitFor(() => expect(held.waiting).toHaveLength(1));
    await signOut();
    whose = "second";
    await connect(makeToken({ sub: "u2", permissions }));
    await open("AP · Payables"); await screen.findByText("Supplier of second");
    whose = "first";
    await held.release();
    expect(screen.getByText("Supplier of second")).toBeInTheDocument();
    expect(screen.queryByText("Supplier of first")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Settings and account" }));
    expect(screen.getByText("Organization org-second")).toBeInTheDocument();
  });

  it("does not sign the next person out when it is a refusal", async () => {
    let answer = { subject: "u1", organization_id: "org-a", permissions };
    mockApi(routes({ "GET /api/v1/me": () => answer }));
    const first = token("u1"), held = holdBack(first, ["/api/v1/me"]);
    render(<App />); await start(first);
    await waitFor(() => expect(held.waiting).toHaveLength(1));
    await signOut();
    await connect(token("u2"));
    answer = respond(401, { detail: "Token expired" });
    await held.release();
    expect(screen.getByText("API connected")).toBeInTheDocument();
    expect(screen.queryByText(/was not accepted/)).toBeNull();
  });

  it("still tells a person that their own sign-in was refused", async () => {
    mockApi(routes({ "GET /api/v1/me": respond(401, { detail: "Token expired" }) }));
    render(<App />); await start(token("u1"));
    expect(await screen.findByText("The access token was not accepted by the API.")).toBeInTheDocument();
  });
});

describe("page addresses", () => {
  it("gives every page its own address", () => {
    const names = MODULE_GROUPS.flatMap(group => group.items).map(item => item.name);
    expect(new Set(names.map(pageAddress)).size).toBe(names.length);
    for (const name of names) { const url = new URL(pageAddress(name), "http://x"); expect(pageAt({ path: url.pathname, query: url.searchParams })).toBe(name); }
    expect(pageAt({ path: "/", query: new URLSearchParams("page=unknown") })).toBe("Overview");
  });

  it("keeps the page after a reload and follows the Back button", async () => {
    mockApi(routes());
    window.history.replaceState({}, "", pageAddress("People directory"));
    render(<App />); await connect(token("u1"));
    expect(screen.getByRole("heading", { level: 1, name: "People directory" })).toBeInTheDocument();
    expect(document.title).toBe("People directory | ASAA");
    await open("AP · Payables");
    act(() => window.history.back());
    expect(await screen.findByRole("heading", { level: 1, name: "People directory" })).toBeInTheDocument();
  });

  it("remembers only a page of the portal while signing in, and only once", () => {
    window.history.replaceState({}, "", `${pageAddress("My work")}&code=secret`);
    rememberAddress();
    expect(sessionStorage.getItem("asaa.return.v1")).toBe("/?page=my-work");
    expect(takeAddress()).toBe("/?page=my-work");
    expect(takeAddress()).toBeNull();
    for (const bad of ["https://evil.example", "//evil.example/x", "javascript:alert(1)"]) { sessionStorage.setItem("asaa.return.v1", bad); expect(takeAddress(), bad).toBeNull(); }
  });
});

describe("the page remembered for signing in", () => {
  it("survives a silent sign-in that failed: the front door does not replace it, another page does", () => {
    sessionStorage.clear();
    window.history.replaceState({}, "", pageAddress("My work"));
    rememberAddress(); // the silent attempt leaves from here
    window.history.replaceState({}, "", "/"); // and comes back to the front door without a sign-in
    rememberAddress(); // the person selects Sign in
    expect(takeAddress()).toBe("/?page=my-work");
    rememberAddress();
    expect(takeAddress()).toBe("/");
    sessionStorage.setItem("asaa.return.v1", "/?page=my-work");
    window.history.replaceState({}, "", pageAddress("My team"));
    rememberAddress();
    expect(takeAddress()).toBe("/?page=my-team");
  });
});

describe("pages whose code is fetched when needed", () => {
  it("shows a placeholder, then a problem with a way to try again, then the page", async () => {
    let online = false;
    const chunk = createChunk(async () => { if (!online) throw new Error("offline"); return { default: () => null }; });
    const { container } = render(<PageGate chunks={[chunk]}><p>The page</p></PageGate>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading the page");
    expect(await screen.findByRole("alert")).toHaveTextContent("This page could not be loaded");
    expect(await axeViolations(container)).toEqual([]);
    online = true;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The page")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps the portal usable when a page breaks", () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    let broken = true;
    const Page = () => { if (broken) throw new Error("broken"); return <p>Works</p>; };
    render(<PageBoundary><Page/></PageBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("This page stopped working");
    broken = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByText("Works")).toBeInTheDocument();
    quiet.mockRestore();
  });
});

describe("movement", () => {
  const original = window.matchMedia;
  afterEach(() => { window.matchMedia = original; });
  it("is left out when the person asked for less, and is short otherwise", () => {
    const node = { animate: vi.fn() };
    window.matchMedia = () => ({ matches: true });
    slideIn(node);
    expect(node.animate).not.toHaveBeenCalled();
    window.matchMedia = () => ({ matches: false });
    slideIn(node);
    const [frames, options] = node.animate.mock.calls[0];
    expect(options.duration).toBeLessThanOrEqual(220);
    expect([...new Set(frames.flatMap(Object.keys))].sort()).toEqual(["opacity", "transform"]);
  });
});

describe("a slow first answer", () => {
  it("says that the server is waking instead of showing zeros", async () => {
    let answer;
    mockApi(routes());
    const quick = globalThis.fetch;
    globalThis.fetch = (url, options) => (new URL(url).pathname === "/api/v1/me" ? new Promise(resolve => { answer = () => resolve(quick(url, options)); }) : quick(url, options));
    render(<App />);
    fireEvent.change(await screen.findByPlaceholderText(/Paste a development access token/), { target: { value: token("u1") } });
    fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
    expect(await screen.findByText("Loading your records…")).toBeInTheDocument();
    expect(screen.queryByText("Suppliers")).toBeNull();
    expect(await screen.findByText(/Waking the ASAA server/, {}, { timeout: 5000 })).toBeInTheDocument();
    await act(async () => { answer(); });
    expect(await screen.findByText("Suppliers")).toBeInTheDocument();
    expect(screen.queryByText(/Waking the ASAA server/)).toBeNull();
  });
});
