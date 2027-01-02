import { readFileSync } from "node:fs";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../src/App.jsx";
import { canOpen } from "../../src/pageAccess.js";
import { axeViolations, makeToken, mockApi, respond } from "./helpers.js";

const source = readFileSync("apps/ap-api/src/asaa_identity/access_roles.py", "utf8");
const permissionsOf = name => source.match(new RegExp(`^${name} = frozenset\\("""([\\s\\S]*?)"""`, "m"))[1].trim().split(/\s+/);
const EMPLOYEE = permissionsOf("EMPLOYEE"), HR = [...EMPLOYEE, ...permissionsOf("HR")], APPROVER = [...EMPLOYEE, ...permissionsOf("APPROVER")];
const OWNER = [...HR, ...APPROVER, "privacy:notice:publish", "privacy:retention:write"];
const P = "/api/v1/privacy", PAGE = "Privacy & data retention";
const NOTICE = { id: "n1", number: 2, title: "Privacy notice for employees", body: "What we store.\nTEST DATA", published_at: "2026-12-30T06:00:00Z" };
const RETENTION = [{ category: "documents", label: "Employee documents", deletable: true, keep_months: null, basis: null }, { category: "payroll", label: "Pay, payroll and timesheets", deletable: false, keep_months: 96, basis: "Company rule" }];
const erasure = { id: "r1", employee_id: "e1", employee_name: "Asha Rao", kind: "erasure", status: "Pending Approval", details: null, created_at: "2026-12-30T06:00:00Z", created_by: "hr", submitted_by: "hr", answer: null, outcome: null };
const PLAN = [{ label: "Employee documents", records: 2, action: "deleted", reason: null, keep_until: null }, { label: "Payroll entries", records: 12, action: "kept", reason: "Payments depend on this record.", keep_until: "2034-12-30" }];
const DATA = { [`GET ${P}/retention`]: RETENTION, [`GET ${P}/notices`]: { notices: [], starter: { title: "Privacy notice", body: "Text with [Fill in: contact] left open" }, fill_in: "[Fill in" } };

let saved;
beforeEach(() => { saved = []; URL.createObjectURL = vi.fn(blob => { saved.push(blob); return "blob:x"; }); URL.revokeObjectURL = vi.fn(); });
afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

const signIn = async (permissions, routes = {}, subject = "u1") => {
  const all = { "GET /health": { status: "ok" }, "GET /api/v1/me": { subject, organization_id: "org-a", permissions: [] }, "GET /api/v1/my/profile": { linked: true, name: "Test Person" }, "GET /api/v1/team/subjects": {},
    "GET /api/v1/my/leave": { balances: [], requests: [] }, ...DATA, ...routes };
  const calls = mockApi(new Proxy(all, { get: (known, route) => (route in known ? known[route] : String(route).endsWith("/summary") ? { by_status: {}, review_overdue: 0 } : String(route).startsWith("GET ") ? [] : undefined) }));
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken({ sub: subject, name: "Test Person", org_id: "org-a", permissions }));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
  return calls;
};
const open = name => userEvent.click(within(document.querySelector("nav")).getByRole("button", { name }));
const changes = calls => calls.filter(call => call.method !== "GET").map(call => [`${call.method} ${call.path.replace(P, "")}`, call.body]);

describe("privacy notice", () => {
  it("is shown after sign-in until this version is confirmed, and stays readable from the settings menu", async () => {
    const calls = await signIn(EMPLOYEE, { [`GET ${P}/notice`]: { notice: NOTICE, accepted_at: null }, [`POST ${P}/notice/accept`]: { notice_id: "n1", accepted_at: "2026-12-30T07:00:00Z" } });
    const dialog = await screen.findByRole("dialog", { name: NOTICE.title });
    expect(within(dialog).getByText(/What we store/)).toBeInTheDocument();
    expect(await axeViolations(document.body)).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Later" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Settings and account" }));
    await userEvent.click(screen.getByRole("button", { name: "Privacy notice" }));
    await userEvent.click(screen.getByRole("button", { name: "I have read this notice" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(changes(calls)).toEqual([["POST /notice/accept", { notice_id: "n1" }]]);
    await userEvent.click(screen.getByRole("button", { name: "Settings and account" }));
    await userEvent.click(screen.getByRole("button", { name: "Privacy notice" }));
    expect(screen.getByText(/You confirmed this version on/)).toBeInTheDocument();
  });

  it("is not opened again by Refresh for someone who closed it in this visit, but a new version is", async () => {
    let id = "n1", asleep = false;
    const calls = await signIn(EMPLOYEE, { [`GET ${P}/notice`]: () => ({ notice: { ...NOTICE, id }, accepted_at: null }), "GET /api/v1/me": () => (asleep ? respond(502, {}) : { subject: "u1", organization_id: "org-a" }) });
    const asked = () => calls.filter(call => call.path === `${P}/notice`).length;
    await userEvent.click(within(await screen.findByRole("dialog", { name: NOTICE.title })).getByRole("button", { name: "Later" }));
    const refresh = () => userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await refresh();
    await waitFor(() => expect(asked()).toBe(2));
    expect(screen.queryByRole("dialog")).toBeNull();
    asleep = true; // the server falls asleep and comes back
    await refresh();
    const retry = await screen.findByRole("button", { name: "Retry" });
    asleep = false;
    await userEvent.click(retry);
    await screen.findByText("API connected");
    await waitFor(() => expect(asked()).toBeGreaterThan(2));
    expect(screen.queryByRole("dialog")).toBeNull();
    id = "n2";
    await refresh();
    expect(await screen.findByRole("dialog", { name: NOTICE.title })).toBeInTheDocument();
  });

  it.each([["confirmed", { notice: NOTICE, accepted_at: "2026-12-30T07:00:00Z" }], ["not published", { notice: null, accepted_at: null }], ["missing on an older server", respond(404, { detail: "Not Found" })]])("does not interrupt anybody when it is %s", async (_, answer) => {
    const calls = await signIn(EMPLOYEE, { [`GET ${P}/notice`]: answer });
    await waitFor(() => expect(calls.some(call => call.path === `${P}/notice`)).toBe(true));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is drafted by HR and published by the owner only after a review", async () => {
    const draft = { ...NOTICE, id: "d1", number: 1, status: "Draft", version: 3, body: "A complete text for everybody.", published_at: null, confirmed_by: 0 };
    let calls = await signIn(HR, { [`PUT ${P}/notices/draft`]: draft });
    await open(PAGE);
    const form = await screen.findByRole("form", { name: "Privacy notice" });
    expect(screen.getByText("Draft, needs the owner's review")).toBeInTheDocument();
    expect(within(form).getByText(/Replace every part marked/)).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(changes(calls)).toEqual([["PUT /notices/draft", { title: "Privacy notice", body: "Text with [Fill in: contact] left open", expected_version: null }]]));
    cleanup();
    const notices = { ...DATA[`GET ${P}/notices`], notices: [draft] };
    await signIn(HR, { [`GET ${P}/notices`]: notices });
    await open(PAGE);
    expect(await screen.findByText("Only the owner can publish this draft.")).toBeInTheDocument();
    cleanup();
    calls = await signIn(OWNER, { [`GET ${P}/notices`]: notices, [`POST ${P}/notices/d1/publish`]: {} });
    await open(PAGE);
    const publish = await screen.findByRole("button", { name: "Publish version 1" });
    expect(publish).toBeDisabled();
    await userEvent.click(screen.getByLabelText("I have reviewed this text for the organization"));
    await userEvent.click(publish);
    await waitFor(() => expect(changes(calls)).toEqual([["POST /notices/d1/publish", { expected_version: 3, reviewed: true }]]));
  });
});

describe("personal-data requests", () => {
  it("shows the page to HR and approvers only", () => {
    expect([HR, APPROVER, OWNER].every(permissions => canOpen(PAGE, { permissions }))).toBe(true);
    expect(canOpen(PAGE, { permissions: [...EMPLOYEE, ...permissionsOf("MANAGER"), ...permissionsOf("FINANCE"), ...permissionsOf("RECEIVABLES"), ...permissionsOf("PAYABLES")] })).toBe(false);
  });

  it("lets a person ask under My work", async () => {
    const calls = await signIn(EMPLOYEE, { [`POST ${P}/my/requests`]: {} });
    await open("My work");
    const form = await screen.findByRole("form", { name: "Ask about my data" });
    await userEvent.selectOptions(within(form).getByLabelText("I ask for"), "erasure");
    await userEvent.click(within(form).getByRole("button", { name: "Send request" }));
    await waitFor(() => expect(changes(calls)).toEqual([["POST /my/requests", { kind: "erasure", details: null }]]));
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("lets HR place a hold, start an erasure and hand over a copy", async () => {
    const access = { ...erasure, id: "r2", kind: "access", status: "Open", submitted_by: null };
    const calls = await signIn(HR, { "GET /api/v1/hr/employees": [{ id: "e1", first_name: "Asha", last_name: "Rao" }], [`GET ${P}/requests`]: [erasure, access], [`POST ${P}/requests`]: erasure, [`POST ${P}/people/e1/holds`]: {},
      [`POST ${P}/people/e1/export`]: { data: { sections: [{ title: "Personal details", records: [{ first_name: "Asha" }] }] }, mentions: [] } });
    await open(PAGE);
    const form = await screen.findByRole("form", { name: "Personal-data request" });
    await within(form).findByRole("option", { name: "Asha Rao" });
    await userEvent.selectOptions(within(form).getByLabelText("Person"), "e1");
    await userEvent.selectOptions(within(form).getByLabelText("What is needed"), "hold");
    await userEvent.type(within(form).getByLabelText("Reason"), "Court case");
    await userEvent.click(within(form).getByRole("button", { name: "Place hold" }));
    await waitFor(() => expect(within(form).getByLabelText("What is needed")).toHaveValue("access"));
    await userEvent.selectOptions(within(form).getByLabelText("Person"), "e1");
    await userEvent.selectOptions(within(form).getByLabelText("What is needed"), "erasure");
    await userEvent.click(within(form).getByRole("button", { name: "Send for approval" }));
    await waitFor(() => expect(changes(calls)).toEqual([["POST /people/e1/holds", { reason: "Court case" }], ["POST /requests", { employee_id: "e1", kind: "erasure", details: null }]]));
    expect(screen.queryByRole("button", { name: /^Approve and erase/ })).toBeNull(); // the sender cannot approve
    await userEvent.click(screen.getByRole("button", { name: "Download copy: Copy of the data, Asha Rao" }));
    expect(await screen.findByText(/Read it before you hand it over/)).toBeInTheDocument();
    expect(saved).toHaveLength(1);
    expect(screen.queryByText("Retention rules")).toBeNull(); // HR does not read that register
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("makes the approver look at the consequences and give a reason before erasing", async () => {
    const preview = { blockers: [], plan: PLAN, files: ["drive://asha/passport.pdf"], mentions: [{ register: "er_case", code: "ER-1", revision: 1 }], outside: ["Database backups"] };
    const calls = await signIn(APPROVER, { [`GET ${P}/requests`]: [erasure], [`GET ${P}/people/e1`]: preview, [`POST ${P}/requests/r1/review`]: { ...erasure, status: "Completed" } });
    await userEvent.click(screen.getByRole("button", { name: "Waiting for you: 1" }));
    await userEvent.click(screen.getAllByRole("button", { name: /Erase data of Asha Rao/ })[0]);
    const approve = await screen.findByRole("button", { name: "Approve and erase: Erasure, Asha Rao" });
    await userEvent.type(screen.getByLabelText("Answer for Erasure, Asha Rao"), "Checked");
    expect(approve).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Show what happens: Erasure, Asha Rao" }));
    const details = await screen.findByRole("region", { name: "Erasure of Asha Rao" });
    for (const text of ["Kept, no longer linked to the name", "Not erased; check these yourself", "Payments depend on this record.", "drive://asha/passport.pdf", "er case ER-1, revision 1", "Database backups"]) expect(within(details).getByText(text), text).toBeInTheDocument();
    expect(await axeViolations(document.body)).toEqual([]);
    await userEvent.click(approve);
    await waitFor(() => expect(changes(calls)).toEqual([["POST /requests/r1/review", { decision: "approve", reason: "Checked" }]]));
  });

  it("shows what blocks an erasure, and what was kept after it", async () => {
    await signIn(APPROVER, { [`GET ${P}/requests`]: [erasure, { ...erasure, id: "r3", employee_name: "Erased person 1", status: "Completed", outcome: PLAN }], [`GET ${P}/people/e1`]: { blockers: [{ code: "legal_hold", message: "A legal hold is active for this person." }], plan: PLAN, files: [], mentions: [], outside: [] } });
    await open(PAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Show what happens: Erasure, Asha Rao" }));
    expect(await screen.findByText("A legal hold is active for this person.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show what was done: Erasure, Erased person 1" }));
    await userEvent.click(await screen.findByRole("button", { name: "Download this list for the person" }));
    expect(saved).toHaveLength(1);
  });

  it("lets only the owner set retention periods", async () => {
    await signIn(HR);
    await open(PAGE);
    expect(await screen.findByText(/Only the owner can change them/)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Retention: Employee documents" })).toBeNull();
    cleanup();
    const calls = await signIn(OWNER, { [`PUT ${P}/retention/documents`]: {} });
    await open(PAGE);
    const form = await screen.findByRole("form", { name: "Retention: Employee documents" });
    await userEvent.type(within(form).getByLabelText("Months after leaving"), "24");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(changes(calls)).toEqual([["PUT /retention/documents", { keep_months: 24, basis: null }]]));
  });
});
