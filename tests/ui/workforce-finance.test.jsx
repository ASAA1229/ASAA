import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { parseWorkforceRoute, workforcePermissions, workforceSections } from "../../src/WorkforceFinanceModule.jsx";
import { makeToken, mockApi, respond } from "./helpers.js";

const EMPLOYEE = ["expense:claim:read", "expense:claim:write", "expense:claim:submit"];
const APPROVER = ["expense:claim:read", "expense:claim:read:all", "expense:claim:review", "ar:customer:read", "ar:customer:write", "ar:customer:status", "supplier:read"];

const claim = (over = {}) => ({ id: "x1", employee_subject: "emp", description: "Client visit taxi", category_code: "TRAVEL", expense_date: "2026-12-01",
  amount: "320.00", currency: "INR", status: "Submitted", version: 2, created_at: "2026-12-01T10:00:00Z", merchant: null, receipt_reference: null,
  project_reference: null, reviewed_by: null, reviewed_at: null, review_reason: null, reimbursement_reference: null, policy_flags: null, ...over });

const base = {
  "GET /api/v1/me": { subject: "u1" },
  "GET /api/v1/workforce-finance/expenses": [],
  "GET /api/v1/workforce-finance/expense-policies": { rules: [] },
};

/** Open the app at a deep URL (as a browser refresh would) and sign in. */
async function openAt(path, sub, permissions, routes = {}) {
  window.history.replaceState({}, "", path);
  const calls = mockApi({ ...base, ...routes });
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken({ sub, org_id: "org-a", permissions }));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
  return calls;
}
const sectionNav = () => screen.getByRole("navigation", { name: "Workforce finance sections" });

describe("workforce finance routing and permissions", () => {
  it("parses refresh-safe routes", () => {
    expect(parseWorkforceRoute("/workforce-finance")).toEqual({ section: "overview", id: null, mode: "list" });
    expect(parseWorkforceRoute("/workforce-finance/claims/new")).toEqual({ section: "claims", id: null, mode: "new" });
    expect(parseWorkforceRoute("/workforce-finance/claims/x1")).toEqual({ section: "claims", id: "x1", mode: "detail" });
    expect(parseWorkforceRoute("/workforce-finance/customers/c1/edit")).toEqual({ section: "customers", id: "c1", mode: "edit" });
  });

  it("shows only the sections the session's permissions allow", () => {
    expect(workforceSections(workforcePermissions({ permissions: EMPLOYEE })).map(s => s.label)).toEqual(["Overview", "Expense claims"]);
    expect(workforceSections(workforcePermissions({ permissions: APPROVER })).map(s => s.label))
      .toEqual(["Overview", "Expense claims", "Customers", "Suppliers", "Approvals", "Reports"]);
  });

  it("the Expenses nav item opens /workforce-finance and an employee sees no approval or all-claims UI", async () => {
    await openAt("/", "emp", EMPLOYEE);
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: /^Expenses/ }));
    expect(window.location.pathname).toBe("/workforce-finance");
    const nav = sectionNav();
    expect(within(nav).queryByText("Approvals")).not.toBeInTheDocument();
    await userEvent.click(within(nav).getByText("Expense claims"));
    expect(await screen.findByRole("heading", { name: "My expense claims" })).toBeInTheDocument();
    expect(screen.queryByText("All claims")).not.toBeInTheDocument();
  });

  it("an employee who types the approvals URL is told it is not available", async () => {
    await openAt("/workforce-finance/approvals", "emp", EMPLOYEE);
    expect(await screen.findByText(/not available for your account/)).toBeInTheDocument();
  });

  it("restores a claim detail page from the URL and lists documents and history", async () => {
    const calls = await openAt("/workforce-finance/claims/x1", "emp", EMPLOYEE, {
      "GET /api/v1/workforce-finance/expenses/x1": claim({ status: "Draft", version: 1 }),
      "GET /api/v1/workforce-finance/expenses/x1/history": [{ id: "h1", action: "expense.created", actor_id: "emp", created_at: "2026-12-01T10:00:00Z", details: {} }],
      "GET /api/v1/workforce-finance/expenses/x1/attachments": [{ id: "a1", file_name: "taxi.pdf", storage_reference: "private-object://r/taxi.pdf" }],
    });
    expect(await screen.findByRole("heading", { name: "Client visit taxi" })).toBeInTheDocument();
    expect(await screen.findByText("taxi.pdf")).toBeInTheDocument();
    expect(screen.getByText("Claim created")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/workforce-finance/claims/x1/edit");
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(calls.some(c => c.path === "/api/v1/workforce-finance/expenses/x1")).toBe(true);
  });

  it("shows a not-found message for a claim the API does not return", async () => {
    await openAt("/workforce-finance/claims/missing", "emp", EMPLOYEE, {
      "GET /api/v1/workforce-finance/expenses/missing": respond(404, { detail: "Expense claim not found" }),
    });
    expect(await screen.findByText(/not found, or your account cannot see it/)).toBeInTheDocument();
  });

  it("an approver approves a colleague's claim from the approvals queue with a reason", async () => {
    let current = claim();
    const calls = await openAt("/workforce-finance/approvals", "boss", APPROVER, {
      "GET /api/v1/workforce-finance/expenses": () => [current],
      "GET /api/v1/workforce-finance/expenses/x1": () => current,
      "GET /api/v1/workforce-finance/expenses/x1/history": [],
      "GET /api/v1/workforce-finance/expenses/x1/attachments": [],
      "POST /api/v1/workforce-finance/expenses/x1/review": () => { current = claim({ status: "Approved", version: 3, reviewed_by: "boss" }); return current; },
    });
    await userEvent.click(await screen.findByRole("link", { name: "Client visit taxi" }));
    expect(window.location.pathname).toBe("/workforce-finance/approvals/x1");
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();
    await userEvent.type(screen.getByPlaceholderText("Reason for your decision"), "Receipt checked");
    await userEvent.click(approve);
    expect(await screen.findByText("Claim approved.")).toBeInTheDocument();
    const review = calls.find(c => c.method === "POST" && c.path.endsWith("/review"));
    expect(review.body).toEqual({ expected_version: 2, decision: "approve", reason: "Receipt checked" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument());
  });

  it("does not offer review on the approver's own claim", async () => {
    await openAt("/workforce-finance/approvals/x1", "emp", [...APPROVER, ...EMPLOYEE], {
      "GET /api/v1/workforce-finance/expenses/x1": claim(),
      "GET /api/v1/workforce-finance/expenses/x1/history": [],
      "GET /api/v1/workforce-finance/expenses/x1/attachments": [],
    });
    await screen.findByRole("heading", { name: "Client visit taxi" });
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("creates a claim and lands on its detail page", async () => {
    const calls = await openAt("/workforce-finance/claims/new", "emp", EMPLOYEE, {
      "POST /api/v1/workforce-finance/expenses": () => respond(201, claim({ id: "new1", status: "Draft", version: 1 })),
      "GET /api/v1/workforce-finance/expenses/new1": claim({ id: "new1", status: "Draft", version: 1 }),
      "GET /api/v1/workforce-finance/expenses/new1/history": [],
      "GET /api/v1/workforce-finance/expenses/new1/attachments": [],
    });
    await userEvent.type(await screen.findByLabelText("Category code"), "TRAVEL");
    await userEvent.type(screen.getByLabelText("Description"), "Client visit taxi");
    await userEvent.type(screen.getByLabelText("Amount"), "320");
    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(window.location.pathname).toBe("/workforce-finance/claims/new1"));
    const post = calls.find(c => c.method === "POST");
    expect(post.body).toMatchObject({ category_code: "TRAVEL", description: "Client visit taxi", amount: "320", currency: "INR", merchant: null });
  });

  it("customers have list, detail, edit and status pages backed by the API", async () => {
    let customer = { id: "c1", legal_name: "Acme Traders", trading_name: null, customer_code: "C-1", email: null, phone: null, status: "Active", created_at: "2026-12-01T10:00:00Z" };
    const calls = await openAt("/workforce-finance/customers/c1", "boss", APPROVER, {
      "GET /api/v1/ar/customers/c1": () => customer,
      "POST /api/v1/ar/customers/c1/status": options => { customer = { ...customer, status: JSON.parse(options.body).status }; return customer; },
    });
    expect(await screen.findByRole("heading", { name: "Acme Traders" })).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText("Reason for this change"), "Credit review");
    await userEvent.click(screen.getByRole("button", { name: "Apply status" }));
    expect(await screen.findByText("Status changed to On Hold.")).toBeInTheDocument();
    expect(calls.find(c => c.method === "POST").body).toEqual({ status: "On Hold", reason: "Credit review" });
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/workforce-finance/customers/c1/edit");
  });

  it("supplier detail is addressable by URL and reuses the supplier workspace", async () => {
    await openAt("/workforce-finance/suppliers/s1", "boss", APPROVER, {
      "GET /api/v1/ap/suppliers": [{ id: "s1", legal_name: "Globex Supplies", status: "Pending Verification", version: 1, category: "Stationery" }],
    });
    expect(await screen.findByRole("heading", { name: "Globex Supplies" })).toBeInTheDocument();
    await userEvent.click(within(sectionNav()).getByText("Suppliers"));
    expect(window.location.pathname).toBe("/workforce-finance/suppliers");
    expect(await screen.findByText("Select a supplier")).toBeInTheDocument();
  });
});
