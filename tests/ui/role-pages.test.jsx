import { readFileSync } from "node:fs";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { suggestRole } from "../../src/accessRoles.js";
import { canOpen, pagePermissions, workspaceLabel } from "../../src/pageAccess.js";
import { MODULE_GROUPS } from "../../src/workspaces/registry.js";
import { axeViolations, makeToken, mockApi, respond } from "./helpers.js";

afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

// The real role list of the API, so the pages are checked against the permissions people actually receive.
const source = readFileSync("apps/ap-api/src/asaa_identity/access_roles.py", "utf8");
const sets = Object.fromEntries([...source.matchAll(/^([A-Z]+) = frozenset\("""([\s\S]*?)"""/gm)].map(([, name, text]) => [name, text.trim().split(/\s+/)]));
const ROLES = Object.fromEntries([...source.matchAll(/AccessRole\("(\w+)", "([^"]+)", "[^"]+", "([^"]+)", ([A-Z |]+)/g)]
  .map(([, key, label, description, parts]) => [key, { key, label, description, permissions: parts.split("|").flatMap(part => sets[part.trim()]) }]));
const PAGES = MODULE_GROUPS.flatMap(group => group.items.map(item => item.name));
const pagesOf = key => PAGES.filter(page => canOpen(page, { permissions: ROLES[key].permissions }));

const EVERYDAY = ["Overview", "My work", "Departments & teams", "Policies & procedures", "Settings", "Attendance & shifts", "Timesheets", "Procurement", "Expenses",
  "Knowledge base", "Announcements & communication", "Team spaces & collaboration", "Calendar & meetings"];

describe("pages by role", () => {
  it("has a rule for every page, so a new page cannot be forgotten", () => {
    expect(PAGES.filter(page => pagePermissions(page) === undefined)).toEqual([]);
    expect(PAGES.filter(page => pagePermissions(page) === null)).toEqual(["Overview", "Settings"]);
  });

  it("shows an employee the everyday pages only", () => expect(pagesOf("employee").sort()).toEqual([...EVERYDAY].sort()));

  it.each([
    ["manager", ["My team", "Recruitment", "Portfolio & projects"], ["People directory", "Leave management", "Compensation & payroll", "AR · Receivables", "AP · Payables", "Logins & roles"]],
    ["hr", ["Logins & roles", "People directory", "Recruitment", "Onboarding", "Employment lifecycle", "Leave management", "Compensation & payroll", "Employee relations", "Offboarding", "Employee assets", "Privacy & data retention"], ["AR · Receivables", "AP · Payables", "Accounting & reconciliation", "Identity & access", "Audit trail", "Portfolio & projects"]],
    ["receivables", ["AR · Receivables", "CRM & customer accounts", "Orders & subscriptions"], ["AP · Payables", "People directory", "Accounting & reconciliation", "Leave management"]],
    ["payables", ["AP · Payables", "Contracts & renewals"], ["AR · Receivables", "People directory", "Accounting & reconciliation", "Leave management"]],
    ["finance", ["AR · Receivables", "AP · Payables", "Accounting & reconciliation", "Budgets & forecasting", "Financial reporting", "Cash flow & treasury"], ["People directory", "Leave management", "Logins & roles", "Recruitment"]]
  ])("gives %s the everyday pages plus their own area", (key, shown, hidden) => {
    const pages = pagesOf(key);
    for (const page of [...EVERYDAY, ...shown]) expect(pages, page).toContain(page);
    for (const page of hidden) expect(pages, page).not.toContain(page);
  });

  it("names the workspace after the role", () => {
    expect(Object.keys(ROLES).map(key => workspaceLabel(ROLES[key]))).toEqual(["Employee workspace", "Manager workspace", "HR workspace", "Receivables workspace", "Payables workspace", "Finance workspace", "Approver workspace"]);
    expect(workspaceLabel({ permissions: ["authorization:role:write"] })).toBe("Founder workspace");
  });

  it.each([["HR Manager", "", "hr"], ["AR Executive", "", "receivables"], ["Accounts Payable Clerk", "", "payables"], ["Senior Accountant", "", "finance"], ["Team Lead", "Finance", "manager"], ["Analyst", "Human Resources", "hr"],
    ["Software Engineer", "Engineering", "employee"], ["Architect", "", "employee"], ["", "", "employee"]])("suggests a role for %s in %s", (title, department, role) => expect(suggestRole(title, department)).toBe(role));
});

const signIn = async (permissions, routes = {}) => {
  const calls = mockApi(new Proxy({ "GET /health": { status: "ok" }, "GET /api/v1/me": { subject: "u1", organization_id: "org-a", permissions: [] }, "GET /api/v1/my/profile": { linked: false }, "GET /api/v1/team/subjects": {}, ...routes },
    { get: (all, route) => (route in all ? all[route] : String(route).startsWith("GET ") ? [] : undefined) }));
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken({ sub: "u1", name: "Test Person", org_id: "org-a", permissions }));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
  return calls;
};
const nav = () => document.querySelector("nav");
const open = name => userEvent.click(within(nav()).getByRole("button", { name: new RegExp(`^${name}`) }));

describe("signed-in workspace", () => {
  it("lists only the employee's pages and shows no company figures", async () => {
    await signIn(ROLES.employee.permissions);
    expect(within(nav()).getAllByRole("button").map(button => button.textContent).sort()).toEqual(EVERYDAY.filter(page => page !== "Settings").sort());
    expect(screen.getByText(/EMPLOYEE WORKSPACE/)).toBeInTheDocument();
    for (const text of ["Receivables outstanding", "Financial snapshot", "Customers", "Suppliers", "Add customer", "Add supplier"]) expect(screen.queryByText(text), text).toBeNull();
    expect(screen.getByText("My requests waiting")).toBeInTheDocument();
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("does not open a page of another role by its address", async () => {
    window.history.replaceState({}, "", "/workforce-finance/claims");
    const calls = await signIn(["hr:self:read"]);
    expect(screen.getByText("This page is not part of your role")).toBeInTheDocument();
    expect(calls.some(call => call.path.includes("workforce-finance"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Go to Overview" }));
    expect(screen.getByText("Needs your attention")).toBeInTheDocument();
  });

  it("requests and cancels own leave", async () => {
    const requests = [];
    const calls = await signIn(ROLES.employee.permissions, {
      "GET /api/v1/my/profile": { linked: true, name: "Asha Rao", position_title: "Engineer", manager: "Mia Test" },
      "GET /api/v1/my/leave": () => ({ year: 2027, balances: [{ leave_category: "Annual", entitlement_days: "12.00", remaining_days: "11.00", used_days: 0, pending_days: 1 }], requests }),
      "POST /api/v1/my/leave-requests": options => { requests.push({ id: "l1", status: "Submitted", ...JSON.parse(options.body) }); return requests[0]; },
      "POST /api/v1/my/leave-requests/l1/cancel": () => { requests[0].status = "Cancelled"; return requests[0]; }
    });
    await open("My work");
    expect(await screen.findByText("Mia Test")).toBeInTheDocument();
    const form = await screen.findByRole("form", { name: "Request leave" });
    await userEvent.type(within(form).getByLabelText("Leave type"), "Annual");
    await userEvent.type(within(form).getByLabelText("First day"), "2027-02-01");
    await userEvent.type(within(form).getByLabelText("Last day"), "2027-02-02");
    await userEvent.click(within(form).getByRole("button", { name: "Request leave" }));
    await userEvent.click(await screen.findByRole("button", { name: /Cancel leave from/ }));
    await waitFor(() => expect(screen.getByText("Cancelled")).toBeInTheDocument());
    expect(calls.find(call => call.method === "POST").body).toEqual({ leave_category: "Annual", start_date: "2027-02-01", end_date: "2027-02-02", reason: null });
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("lets a manager decide on team requests, with a reason for time and expenses", async () => {
    const calls = await signIn(ROLES.manager.permissions, {
      "GET /api/v1/team/members": [{ employee_id: "e1", name: "Asha Rao", status: "Active" }], "GET /api/v1/team/subjects": { s1: "Asha Rao" },
      "GET /api/v1/team/leave-requests": [{ id: "l1", employee_name: "Asha Rao", leave_category: "Annual", start_date: "2027-02-01", end_date: "2027-02-02", status: "Submitted" }],
      "GET /api/v1/team/timesheets": [{ id: "t1", employee_subject: "s1", total_hours: "8.00", period_start: "2026-12-01", period_end: "2026-12-07", status: "Submitted", version: 2 }],
      "POST /api/v1/team/leave-requests/l1/review": {}, "POST /api/v1/team/timesheets/t1/review": {}
    });
    await open("My team");
    await userEvent.click(await screen.findByRole("button", { name: "Approve leave of Asha Rao" }));
    const approve = screen.getByRole("button", { name: "Approve timesheet of Asha Rao" });
    expect(approve).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Note for timesheet of Asha Rao"), "Checked");
    await userEvent.click(approve);
    await waitFor(() => expect(calls.filter(call => call.method === "POST").map(call => call.body)).toEqual([{ decision: "Approved", review_note: null }, { decision: "approve", reason: "Checked", expected_version: 2 }]));
    expect(await axeViolations(document.body)).toEqual([]);
  });
});

const CATALOGUE = { automation: true, roles: Object.values(ROLES).map(({ key, label, description }) => ({ key, label, description, needs_approval: key !== "employee" })) };
const PAUSED = { domain: null, address_format: "first.last", active: false, example: null };
const ACCESS = { "GET /api/v1/access/roles": CATALOGUE, "GET /api/v1/access/email-domain": PAUSED };
const employee = { id: "e1", first_name: "Asha", last_name: "Rao", work_email: "asha@personal.test", employment_type: "Employee", status: "Active" };

describe("logins", () => {
  it("adds an employee and asks for the login that fits the job role in one step", async () => {
    const calls = await signIn(ROLES.hr.permissions, { ...ACCESS, "GET /api/v1/hr/employees": [employee],
      "POST /api/v1/hr/employees": { ...employee, id: "e2" }, "POST /api/v1/hr/employees/e2/employment-records": {}, "POST /api/v1/access/requests": { status: "Pending Approval", role_label: "Accounts payable (AP)" } });
    await open("People directory");
    const form = await screen.findByRole("form", { name: "Add employee" });
    const login = await within(form).findByLabelText("Login and pages");
    expect(login).toHaveValue("employee");
    await userEvent.type(within(form).getByLabelText("First name"), "Ravi");
    await userEvent.type(within(form).getByLabelText("Last name"), "Test");
    await userEvent.selectOptions(within(form).getByLabelText("Employment type"), "Employee");
    await userEvent.type(within(form).getByLabelText("Job role (optional)"), "Accounts Payable Clerk");
    await userEvent.selectOptions(within(form).getByLabelText("Reports to (optional)"), "e1");
    expect(login).toHaveValue("payables");
    await userEvent.click(within(form).getByRole("button", { name: "Add employee" }));
    expect(await screen.findByText(/waits for the owner's approval/)).toBeInTheDocument();
    const posts = calls.filter(call => call.method === "POST");
    expect(posts[1].body).toMatchObject({ position_title: "Accounts Payable Clerk", manager_employee_id: "e1" });
    expect(posts[2]).toMatchObject({ path: "/api/v1/access/requests", body: { employee_id: "e2", role_key: "payables" } });
  });

  it("says so when the employee was saved but the login was refused", async () => {
    await signIn(ROLES.hr.permissions, { ...ACCESS, "POST /api/v1/hr/employees": employee, "POST /api/v1/access/requests": respond(409, { detail: { code: "email_in_use", message: "Another employee already uses this address to sign in." } }) });
    await open("People directory");
    const form = await screen.findByRole("form", { name: "Add employee" });
    await within(form).findByLabelText("Login and pages");
    await userEvent.type(within(form).getByLabelText("First name"), "Asha");
    await userEvent.type(within(form).getByLabelText("Last name"), "Rao");
    await userEvent.selectOptions(within(form).getByLabelText("Employment type"), "Employee");
    await userEvent.click(within(form).getByRole("button", { name: "Add employee" }));
    expect(await screen.findByText(/The employee was created, but the login was not requested.*already uses this address/)).toBeInTheDocument();
  });

  const waiting = { id: "r1", employee_name: "Asha Rao", email: "asha@personal.test", role_key: "finance", role_label: "Finance", status: "Pending Approval", requested_at: "2026-12-30T06:00:00Z" };
  it("lets only the owner approve and change the e-mail domain", async () => {
    await signIn(ROLES.hr.permissions, { ...ACCESS, "GET /api/v1/access/requests": [waiting] });
    await open("Logins & roles");
    expect(await screen.findByRole("button", { name: "Withdraw: Asha Rao, Finance" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Approve/ })).toBeNull();
    expect(screen.getByText("Only the owner can change this.")).toBeInTheDocument();
    cleanup();
    const calls = await signIn([...ROLES.hr.permissions, "identity:access:approve", "identity:email-domain:write"], { ...ACCESS, "GET /api/v1/access/requests": [waiting], "POST /api/v1/access/requests/r1/review": {}, "PUT /api/v1/access/email-domain": {} });
    await open("Logins & roles");
    await userEvent.click(await screen.findByRole("button", { name: "Approve: Asha Rao, Finance" }));
    const form = screen.getByRole("form", { name: "Company e-mail domain" });
    const on = within(form).getByRole("button", { name: "Turn on" });
    await userEvent.type(within(form).getByLabelText("Domain"), "company.test");
    expect(on).toBeDisabled(); // ownership has to be confirmed first
    await userEvent.click(within(form).getByRole("checkbox"));
    await userEvent.click(on);
    await waitFor(() => expect(calls.filter(call => call.method !== "GET").map(call => call.body)).toEqual([{ decision: "approve" }, { domain: "company.test", address_format: "first.last", active: true, ownership_confirmed: true }]));
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("explains that nothing is sent while automatic invitations are off", async () => {
    await signIn(ROLES.hr.permissions, { ...ACCESS, "GET /api/v1/access/roles": { ...CATALOGUE, automation: false } });
    await open("Logins & roles");
    expect(await screen.findByText("Automatic invitations are off.")).toBeInTheDocument();
  });
});
