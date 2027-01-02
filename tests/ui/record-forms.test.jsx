// A form that is open keeps its text when the page loads again. It must still belong to one record and to the version it was opened with.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { navigate } from "../../src/router.js";
import { makeToken, mockApi, respond } from "./helpers.js";

const permissions = ["expense:claim:read", "expense:claim:write", "ar:customer:read", "ar:customer:write", "supplier:read", "supplier:write", "organization:profile:read", "organization:profile:write",
  "organization:structure:read", "organization:structure:write", "masterdata:domain:read", "masterdata:domain:write", "register:policy:read", "register:policy:write"];
const WF = "/api/v1/workforce-finance";
const claim = (id, over = {}) => ({ id, employee_subject: "emp", description: `Taxi ${id}`, category_code: "TRAVEL", expense_date: "2026-12-01", amount: "320.00", currency: "INR", status: "Draft", version: 2, ...over });
const customer = (id, over = {}) => ({ id, legal_name: `Customer ${id}`, trading_name: null, customer_code: `C-${id}`, email: null, phone: null, status: "Active", ...over });

/** Open the app at an address and sign in. Every read that a test does not name answers with an empty list. */
async function openAt(address, routes) {
  window.history.replaceState({}, "", address);
  const all = { "GET /health": { status: "ok" }, "GET /api/v1/me": { subject: "emp", organization_id: "org-a" }, [`GET ${WF}/expense-policies`]: { rules: [] }, ...routes };
  const calls = mockApi(new Proxy(all, { get: (known, route) => (route in known ? known[route] : String(route).startsWith("GET ") ? [] : undefined) }));
  render(<App />);
  fireEvent.change(await screen.findByPlaceholderText(/Paste a development access token/), { target: { value: makeToken({ sub: "emp", org_id: "org-a", permissions }) } });
  fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
  return calls;
}
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = name => fireEvent.click(screen.getByRole("button", { name }));
const changes = calls => calls.filter(call => call.method !== "GET");

describe("a form belongs to one record", () => {
  it("shows and saves the claim in the address, not the one before it", async () => {
    const calls = await openAt("/workforce-finance/claims/x1/edit", { [`GET ${WF}/expenses/x1`]: claim("x1"), [`GET ${WF}/expenses/x2`]: claim("x2", { version: 7 }), [`PUT ${WF}/expenses/x2`]: claim("x2") });
    await screen.findByDisplayValue("Taxi x1");
    type(/^Description/, "Typed for x1");
    act(() => navigate("/workforce-finance/claims/x2/edit"));
    expect(await screen.findByDisplayValue("Taxi x2")).toBeInTheDocument();
    press("Save changes");
    await waitFor(() => expect(changes(calls)).toHaveLength(1));
    expect(changes(calls)[0]).toMatchObject({ path: `${WF}/expenses/x2`, body: { description: "Taxi x2", expected_version: 7 } });
  });

  it("shows and saves the customer in the address, not the one before it", async () => {
    const calls = await openAt("/workforce-finance/customers/c1/edit", { "GET /api/v1/ar/customers/c1": customer("c1"), "GET /api/v1/ar/customers/c2": customer("c2"), "PATCH /api/v1/ar/customers/c2": customer("c2") });
    await screen.findByDisplayValue("Customer c1");
    type("Legal name", "Typed for c1");
    act(() => navigate("/workforce-finance/customers/c2/edit"));
    expect(await screen.findByDisplayValue("Customer c2")).toBeInTheDocument();
    type("Phone", "123");
    press("Save customer");
    await waitFor(() => expect(changes(calls)).toHaveLength(1));
    expect(changes(calls)[0]).toMatchObject({ path: "/api/v1/ar/customers/c2", body: { phone: "123" } });
  });

  it("does not carry a typed reason over to another claim", async () => {
    await openAt("/workforce-finance/claims/x1", { [`GET ${WF}/expenses/x1`]: claim("x1"), [`GET ${WF}/expenses/x2`]: claim("x2") });
    await screen.findByRole("heading", { name: "Taxi x1" });
    type("File name", "x1.pdf");
    act(() => navigate("/workforce-finance/claims/x2"));
    await screen.findByRole("heading", { name: "Taxi x2" });
    expect(screen.getByLabelText("File name")).toHaveValue("");
  });
});

describe("somebody else changes the record while a form is open", () => {
  const unit = { id: "u1", unit_type: "Department", name: "Sales", unit_code: "SAL", status: "Active", owner_subject: "o", created_by: "x", version: 2 };
  const domain = { id: "d1", domain_code: "CUS", name: "Customers", authoritative_source: "ASAA", owner_subject: "o", steward_subject: "s", version: 2 };
  const policy = { id: "r1", register_type: "policy", code: "POL-001", revision: 1, title: "Code of conduct", summary: null, status: "Draft", owner_subject: "o", created_by: "x", data: {}, version: 2 };
  const catalogue = [{ key: "policy", label: "Policy or procedure", plural: "Policies and procedures", fields: [] }];
  const profile = { display_name: "ASAA", lifecycle_status: "Active", timezone: "Asia/Kolkata", version: 2 };
  const supplier = { id: "s1", legal_name: "Acme", status: "Draft", version: 2 };
  const edit = async name => fireEvent.click(await screen.findByRole("button", { name }));

  it.each([
    ["an expense claim", "/workforce-finance/claims/x1/edit", `${WF}/expenses/x1`, n => claim("x1", { version: n }), `PUT ${WF}/expenses/x1`, null, /^Description/, "Save changes"],
    ["a supplier", "/workforce-finance/suppliers/s1/edit", "/api/v1/ap/suppliers", n => [{ ...supplier, version: n }], "PATCH /api/v1/ap/suppliers/s1", null, "Legal name", /Save supplier/],
    ["the organization profile", "/?page=organization-and-entities", "/api/v1/administration/profile", n => ({ ...profile, version: n }), "PATCH /api/v1/administration/profile", "Edit profile", "Display name", "Save profile"],
    ["a department", "/?page=departments-and-teams", "/api/v1/administration/units", n => [{ ...unit, version: n }], "PATCH /api/v1/administration/units/u1", "Edit", /^(Unit name|Name)/, /^Save/],
    ["a master-data domain", "/?page=master-data", "/api/v1/master-data/domains", n => [{ ...domain, version: n }], "PATCH /api/v1/master-data/domains/d1", "Edit", "Domain name", "Save domain"],
    ["a register record", "/?page=policies-and-procedures", "/api/v1/registers/policy", n => [{ ...policy, version: n }], "PATCH /api/v1/registers/policy/r1", "Edit draft", "Title", "Save draft"],
  ])("saves %s with the version it was opened with, so the other change is not overwritten", async (_, address, path, answer, write, editButton, label, saveButton) => {
    let version = 2;
    const calls = await openAt(address, { "GET /api/v1/registers/types": catalogue, "GET /api/v1/registers/policy/summary": { by_status: {}, review_overdue: 0 }, [`GET ${path}`]: () => answer(version),
      [write]: respond(409, { detail: { code: "version_conflict", current_version: 3 } }) });
    if (editButton === "Edit draft") await edit(/^Open POL-001/);
    if (editButton) await edit(editButton);
    await screen.findByLabelText(label);
    type(label, "My own text");
    version = 3;
    const before = calls.filter(call => call.path === path).length;
    fireEvent.click(document.querySelector(".welcome-actions .btn-compact:has(.lucide-refresh-cw)"));
    await waitFor(() => expect(calls.filter(call => call.path === path).length).toBeGreaterThan(before));
    await waitFor(() => expect(screen.getByRole("button", { name: saveButton })).toBeEnabled());
    expect(screen.getByLabelText(label)).toHaveValue("My own text");
    press(saveButton);
    await waitFor(() => expect(changes(calls)).toHaveLength(1));
    expect(changes(calls)[0].body.expected_version).toBe(2);
    expect(await screen.findByText(/Nothing was saved/)).toBeInTheDocument();
    expect(screen.getByLabelText(label)).toHaveValue("My own text");
  });

  it("sends only the customer fields that were changed here, because customers have no version", async () => {
    let email = null;
    const calls = await openAt("/workforce-finance/customers/c1/edit", { "GET /api/v1/ar/customers/c1": () => customer("c1", { email }), "PATCH /api/v1/ar/customers/c1": customer("c1") });
    await screen.findByDisplayValue("Customer c1");
    type("Phone", "123");
    email = "new@example.test";
    fireEvent.click(within(document.querySelector(".welcome-actions")).getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(calls.filter(call => call.path === "/api/v1/ar/customers/c1")).toHaveLength(2));
    press("Save customer");
    await waitFor(() => expect(changes(calls)).toHaveLength(1));
    expect(changes(calls)[0].body).toEqual({ phone: "123" });
  });
});
