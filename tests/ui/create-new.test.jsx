import { readFileSync } from "node:fs";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { CREATE_OPTIONS, createSections } from "../../src/createOptions.js";
import { canOpen } from "../../src/pageAccess.js";
import { MODULE_GROUPS } from "../../src/workspaces/registry.js";
import { axeViolations, makeToken, mockApi } from "./helpers.js";

afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

const PAGES = MODULE_GROUPS.flatMap(group => group.items.map(item => item.name));
const EVERYTHING = [...new Set(CREATE_OPTIONS.flatMap(option => option.needs))];
const labels = (page, permissions = EVERYTHING) => createSections(page, { permissions }).flatMap(section => section.options.map(option => option.label));
// The register names come from the server's own catalogue, so a rename there fails here.
const CATALOGUE = [...readFileSync("apps/ap-api/src/asaa_registers/catalog.py", "utf8").matchAll(/RegisterType\("(\w+)", "([^"]+)", "([^"]+)", "([^"]+)"/g)]
  .map(([, key, workspace, label, plural]) => ({ key, workspace, label, plural, fields: [] }));

describe("Create new choices", () => {
  it("offers receivables records only on the receivables page and payables records only on the payables page", () => {
    expect(labels("AR · Receivables")).toEqual(["Customer", "Customer invoice", "Customer receipt", "Receipt allocation", "Credit note", "Debit note", "Refund", "Customer claim or dispute"]);
    expect(labels("AP · Payables")).toEqual(["Supplier", "Purchase request", "Purchase order", "Goods received", "Supplier invoice"]);
  });

  it("offers an HR page its own records only, not those of the other HR pages", () => {
    expect(labels("People directory")).toEqual(["Employee", "Employee document"]);
    expect(labels("Onboarding")).toEqual(["Login for an employee", "Onboarding template", "Onboarding assignment"]);
    expect(labels("Recruitment")).toEqual(["Job vacancy"]);
    for (const page of PAGES) expect(createSections(page, { permissions: EVERYTHING }).length, page).toBeLessThanOrEqual(1);
  });

  it("leaves out what the account may not use, and a page with nothing to create has no choices", () => {
    expect(labels("AR · Receivables", ["ar:customer:write"])).toEqual(["Customer"]);
    expect(labels("AP · Payables", ["ar:customer:write"])).toEqual([]);
    expect(labels("Audit trail")).toEqual([]);
    expect(createSections("AR · Receivables", undefined)).toEqual([]);
  });

  it("opens a page that the menu shows for the same permissions", () => {
    for (const option of CREATE_OPTIONS) expect(canOpen(option.on[0], { permissions: option.needs }), `${option.key}: ${option.on[0]}`).toBe(true);
  });

  it("offers the everyday records on the overview, and every record on its own page", () => {
    expect(labels("Overview")).toEqual(["Leave for myself", "Login for an employee", "Employee", "Timesheet", "Customer", "Customer invoice", "Supplier", "Purchase request", "Expense claim", "Project"]);
    for (const option of CREATE_OPTIONS) for (const page of option.on) expect(labels(page), page).toContain(option.label);
    expect(new Set(CREATE_OPTIONS.map(option => option.key)).size).toBe(CREATE_OPTIONS.length);
    for (const option of CREATE_OPTIONS) for (const page of [...option.on, ...(option.also || [])]) expect(PAGES, `${option.key}: ${page}`).toContain(page);
  });

  it("uses the server's name for every register form", () => {
    for (const option of CREATE_OPTIONS.filter(item => item.key.startsWith("register:"))) {
      expect(option.form).toBe(`New ${CATALOGUE.find(type => `register:${type.key}` === option.key)?.label}`);
    }
  });
});

describe("Create new button", () => {
  const connect = async permissions => {
    // Lists are empty, not refused: a register opens its form after its list has loaded.
    mockApi(new Proxy({ "GET /health": { status: "ok" }, "GET /api/v1/registers/types": CATALOGUE,
      "GET /api/v1/my/profile": { linked: true, name: "TEST DATA" }, "GET /api/v1/my/leave": { balances: [], requests: [] },
      "GET /api/v1/access/roles": { automation: false, roles: [] }, "GET /api/v1/access/email-domain": { domain: null, address_format: "first.last", active: false },
      "GET /api/v1/delivery/dashboard": { task_status: {}, pending_approvals: {}, workload: [], overdue_tasks: [], projects: [] } }, {
      get: (routes, route) => (route in routes ? routes[route] : String(route).endsWith("/summary") ? { by_status: {}, review_overdue: 0 } : String(route).startsWith("GET ") ? [] : undefined)
    }));
    render(<App />);
    fireEvent.change(screen.getByLabelText(/API endpoint|API base/i), { target: { value: "http://127.0.0.1:8001" } });
    fireEvent.change(screen.getByLabelText(/token/i), { target: { value: makeToken({ sub: "owner", organization_id: "org-1", permissions, exp: 4102444800 }) } });
    fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
    await screen.findByText("API connected");
  };
  const nav = () => within(document.querySelector(".sidebar nav"));
  const open = page => fireEvent.click(nav().getByRole("button", { name: page }));
  const create = () => fireEvent.click(screen.getByRole("button", { name: /Create new/ }));

  it("is hidden on a page where nothing can be created", async () => {
    await connect(["audit:read", "hr:employee:write"]);
    open("Audit trail");
    expect(screen.queryByRole("button", { name: /Create new/ })).toBeNull();
    open("People directory");
    expect(screen.getByRole("button", { name: /Create new/ })).toBeTruthy();
  });

  it("opens the form straight away when the page has one choice", async () => {
    await connect(["ar:invoice:read", "ar:invoice:write"]);
    open("AR · Receivables");
    create();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("form", { name: "New invoice" })).toBeTruthy();
  });

  it("shows an accessible dialog", async () => {
    await connect(EVERYTHING);
    create();
    const dialog = screen.getByRole("dialog", { name: "Create new" });
    expect(within(dialog).getByText(/Each page offers its own/)).toBeTruthy();
    expect(dialog.querySelectorAll(".quick-option")).toHaveLength(10);
    expect(await axeViolations(dialog)).toEqual([]);
  });

  // Every choice must end in a form with the cursor in it. Each area has its own signed-in app.
  it.each(MODULE_GROUPS.map(group => [group.group, group.items.map(item => item.name)]))("opens the right form for every choice in %s", async (_, pages) => {
    await connect(EVERYTHING);
    const press = (selector, text) => fireEvent.click([...document.querySelectorAll(selector)].find(node => node.textContent.trim().startsWith(text)));
    const problems = [];
    for (const option of CREATE_OPTIONS.filter(item => pages.includes(item.on[0]))) {
      press(".sidebar nav button", option.path ? "Overview" : option.on[0]);
      press(".welcome-actions button", "Create new");
      if (document.querySelector(".quick-option")) {
        fireEvent.click([...document.querySelectorAll(".quick-option")].find(node => node.textContent === option.label + option.hint));
      }
      if (option.dialog) {
        if (!document.querySelector(".modal form")) problems.push(`${option.key}: no form in the dialog`);
        fireEvent.click(document.querySelector(".modal [aria-label='Close dialog']"));
        continue;
      }
      const selector = option.focus || `form[aria-label="${option.form}"]`;
      const deadline = Date.now() + 1500;
      const ready = () => document.querySelector(selector)?.contains(document.activeElement);
      while (!ready() && Date.now() < deadline) await act(async () => { await new Promise(resolve => { setTimeout(resolve, 15); }); });
      if (!ready()) problems.push(`${option.key}: ${document.querySelector(selector) ? "not focused" : `no ${selector}`}`);
    }
    expect(problems).toEqual([]);
  }, 30000);
});
