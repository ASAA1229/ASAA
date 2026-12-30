import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { describeError } from "../../src/apiErrors.js";
import { count, day } from "../../src/format.js";
import { LIST_LIMIT, decisionRequests, daysOverdue, receivableAges, total, waitingItems } from "../../src/overviewData.js";
import { localDate } from "../../src/timeZones.js";
import { axeViolations, makeToken, mockApi } from "./helpers.js";

afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

const invoice = (due_date, outstanding, more = {}) => ({ id: `${due_date}-${outstanding}`, customer_id: "c1", invoice_number: `INV-${outstanding}`, status: "Issued", currency: "INR", due_date, outstanding: String(outstanding), total: String(outstanding), ...more });

describe("overview figures", () => {
  it("sorts unpaid invoices by how late they are and leaves drafts and paid ones out", () => {
    const rows = [invoice("2026-12-30", 10), invoice("2026-12-29", 20), invoice("2026-11-30", 30), invoice("2026-11-29", 40), invoice("2026-10-31", 50), invoice("2026-10-01", 60), invoice("2026-09-30", 70),
      invoice("2026-01-01", 999, { status: "Draft" }), invoice("2026-01-01", 0, { status: "Paid" }), invoice("2026-01-01", 888, { status: "Void" })];
    const [inr, ...others] = receivableAges(rows, "2026-12-30");
    expect(others).toEqual([]);
    expect(inr).toMatchObject({ currency: "INR", invoices: 7, total: 280, late: 270 });
    expect(inr.ages.map(age => age.amount)).toEqual([10, 50, 90, 60, 70]);
  });

  it("never adds two currencies together", () => {
    const ages = receivableAges([invoice("2026-12-01", 100), invoice("2026-12-01", 200), invoice("2026-12-01", 5, { currency: "USD" })], "2026-12-30");
    expect(ages.map(entry => [entry.currency, entry.total])).toEqual([["INR", 300], ["USD", 5]]);
    expect(receivableAges([], "2026-12-30")).toEqual([]);
  });

  it("says when a list may be longer than what was loaded", () => {
    expect(total([1, 2])).toBe("2");
    expect(total(Array(LIST_LIMIT).fill(0))).toBe("200+");
  });

  it("writes dates and counts plainly", () => {
    expect(day("2026-12-30")).toBe("30 Dec 2026");
    expect([day(""), day("not a date")]).toEqual(["—", "not a date"]);
    expect([count(1, "line"), count(0, "line"), count(2, "entry", "entries")]).toEqual(["1 line", "0 lines", "2 entries"]);
    expect([daysOverdue("2026-12-20", "2026-12-30"), daysOverdue("2027-01-20", "2026-12-30"), daysOverdue("", "2026-12-30")]).toEqual([10, 0, 0]);
  });
});

describe("what waits for a person", () => {
  const data = {
    timesheets: [{ id: "t1", status: "Submitted", employee_subject: "me", total_hours: "1.00" }, { id: "t2", status: "Submitted", employee_subject: "other", total_hours: "8.00" }, { id: "t3", status: "Approved", employee_subject: "other" }],
    purchaseRequests: [{ id: "p1", status: "Submitted", requested_by: "me", title: "Desk" }, { id: "p2", status: "Submitted", requested_by: "other", title: "Chair" }]
  };
  const ids = items => items.map(item => item.id);

  it("lists own records as waiting for someone else, never as own decisions", () => {
    const reviewer = waitingItems(data, { permissions: ["tms:timesheet:review", "procurement:request:review"] }, "me");
    expect([ids(reviewer.decisions), ids(reviewer.mine)]).toEqual([["t2", "p2"], ["t1", "p1"]]);
  });

  it("offers no decision to someone who may only read", () => {
    const reader = waitingItems(data, { permissions: ["tms:timesheet:read:all"] }, "me");
    expect([ids(reader.decisions), ids(reader.mine)]).toEqual([[], ["t1", "p1"]]);
  });

  it("counts a request once when it reaches a person as HR and as manager", () => {
    const leave = { id: "l1", status: "Submitted", leave_category: "Annual" };
    expect(ids(waitingItems({ leaveReviews: [leave], teamLeave: [leave] }, { permissions: [] }, "me").decisions)).toEqual(["l1"]);
  });

  it("asks only for lists the account may read", () => {
    expect(decisionRequests({ permissions: ["expense:claim:read"] })).toEqual([]);
    expect(decisionRequests({ permissions: ["hr:leave:review"] })).toEqual([]);
    expect(decisionRequests({ permissions: ["identity:access:read", "identity:access:approve", "hr:leave:review:team"] }).map(([key]) => key)).toEqual(["teamLeave", "loginRequests"]);
  });
});

it("explains a duplicate instead of showing a code and an identifier", () => {
  const id = "cb9be36f-acee-477a-9b32-feb4b12d1e83";
  expect(describeError({ code: "possible_duplicate_customer", customer_id: id }, 409)).toMatch(/^A customer with the same name or e-mail already exists/);
  expect(describeError({ code: "record_locked", record_id: id, version: 3 }, 409)).toBe("Record locked (version: 3).");
});

const signIn = async (permissions, routes = {}) => {
  const calls = mockApi(new Proxy({ "GET /api/v1/me": { subject: "u1", organization_id: "org-a", permissions: [] }, "GET /api/v1/team/subjects": {}, ...routes }, { get: (all, route) => (route in all ? all[route] : String(route).startsWith("GET ") ? [] : undefined) }));
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken({ sub: "u1", name: "Test Person", org_id: "org-a", permissions }));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
  return calls;
};
const ago = days => localDate(new Date(Date.now() - days * 864e5));

describe("overview, bell and help", () => {
  it("shows real overdue amounts and no illustrative chart", async () => {
    const calls = await signIn(["ar:invoice:read"], { "GET /api/v1/ar/invoices": [invoice(ago(10), 400), invoice(ago(-10), 600)] });
    const panel = screen.getByRole("heading", { name: "Unpaid customer invoices" }).closest("section");
    expect(within(panel).getByText("1–30 days late").closest("li")).toHaveTextContent("₹400");
    expect(within(panel).getByText("Not due yet").closest("li")).toHaveTextContent("₹600");
    expect(screen.getByText("₹400 is past its due date")).toBeInTheDocument();
    expect(screen.queryByText(/illustrative/)).toBeNull();
    expect(calls.some(call => call.path === "/api/v1/ar/invoices")).toBe(true);
  });

  it("opens the page of a waiting request from the bell, and updates the count after a decision", async () => {
    let status = "Submitted";
    await signIn(["hr:team:read", "hr:leave:review:team"], {
      "GET /api/v1/team/leave-requests": () => [{ id: "l1", employee_name: "Asha Rao", leave_category: "Annual", start_date: "2027-02-01", end_date: "2027-02-02", status }],
      "POST /api/v1/team/leave-requests/l1/review": () => { status = "Approved"; return {}; }
    });
    await userEvent.click(screen.getByRole("button", { name: "Waiting for you: 1" }));
    const dialog = screen.getByRole("dialog", { name: "Waiting for you" });
    expect(await axeViolations(document.body)).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: /Annual leave, Asha Rao/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Approve leave of Asha Rao" }));
    expect(await screen.findByRole("button", { name: "Waiting for you: nothing" })).toBeInTheDocument();
  });

  it("explains the page and starts a form from Help", async () => {
    await signIn(["hr:employee:read", "hr:employee:write"]);
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: "People directory" }));
    await userEvent.click(screen.getByRole("button", { name: "Help with this page" }));
    const dialog = screen.getByRole("dialog", { name: "Help" });
    expect(within(dialog).getByText(/You cannot approve your own request/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: /^Employee/ }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(screen.getByRole("form", { name: "Add employee" })).toContainElement(document.activeElement));
  });

  it("jumps to a section of a long page and labels table cells for the phone layout", async () => {
    Element.prototype.scrollIntoView ||= () => {};
    await signIn(["ar:invoice:read", "ar:receipt:read", "ar:credit:read", "ar:debit:read", "ar:dispute:read"], { "GET /api/v1/ar/receipts": [{ id: "r1", customer_id: "c1", received_date: "2026-12-27", currency: "INR", amount: "5" }] });
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: "AR · Receivables" }));
    await waitFor(() => expect(screen.getByText("27 Dec 2026").closest("td")).toHaveAttribute("data-label", "Received"));
    await userEvent.click(await screen.findByRole("button", { name: "On this page" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "On this page" })).getByRole("button", { name: "Disputes" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Disputes" })).toHaveFocus());
  });

  it("makes a wide table reachable with the keyboard and names it", async () => {
    await signIn(["ar:invoice:read", "ar:receipt:read", "ar:credit:read", "ar:debit:read", "ar:dispute:read"]);
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: "AR · Receivables" }));
    await screen.findByRole("button", { name: "On this page" });
    const main = document.getElementById("main-content");
    const panel = document.createElement("section");
    panel.innerHTML = "<h2>Ages</h2><div class='table-wrap'><table><thead><tr><th>Currency</th></tr></thead><tbody><tr><td>INR</td></tr></tbody></table></div>";
    main.append(panel);
    await waitFor(() => expect(screen.getByRole("group", { name: "Ages, table" })).toHaveAttribute("tabindex", "0"));
    panel.remove();
  });

  it("says when no page matches the search", async () => {
    await signIn(["hr:self:read"]);
    await userEvent.type(screen.getByRole("textbox", { name: "Find a module" }), "zzz");
    expect(screen.getByText(/No page is called “zzz”/)).toBeInTheDocument();
  });

  it("finds an employee by code in a longer directory", async () => {
    await signIn(["hr:employee:read"], { "GET /api/v1/hr/employees": Array.from({ length: 6 }, (_, i) => ({ id: `e${i}`, first_name: "Person", last_name: `Nr${i}`, employee_code: `EMP-${i}`, status: "Active" })) });
    await userEvent.click(within(document.querySelector("nav")).getByRole("button", { name: "People directory" }));
    const search = await screen.findByLabelText("Find an employee");
    await userEvent.type(search, "emp-3");
    expect(screen.getByText("Person Nr3")).toBeInTheDocument();
    expect(screen.queryByText("Person Nr1")).toBeNull();
    await userEvent.type(search, "x");
    expect(screen.getByText("Nobody matches")).toBeInTheDocument();
  });
});
