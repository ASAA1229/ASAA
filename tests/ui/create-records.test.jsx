import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { PayablesPanel, ReceivablesAdjustmentsPanel, ReceivablesControlsPanel } from "../../src/OperationsPanels.jsx";
import PeopleWorkspace from "../../src/PeopleWorkspace.jsx";
import { describeError } from "../../src/apiErrors.js";
import { axeViolations, makeToken, mockApi } from "./helpers.js";

afterEach(cleanup);

const type = (label, value, scope = screen) => fireEvent.change(scope.getByLabelText(label), { target: { value } });
/** Panel api stub: answers from `routes` (path without query) and records writes. */
const stub = routes => {
  const writes = [];
  const api = async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path.split("?")[0]}`;
    if (options.method) writes.push([key, options.body ? JSON.parse(options.body) : undefined]);
    const answer = routes[key];
    if (answer instanceof Error) throw answer;
    return answer ?? [];
  };
  return { api, writes };
};

describe("Create new dialog", () => {
  const connect = async permissions => {
    mockApi({ "GET /health": { status: "ok" } });
    render(<App />);
    type(/API endpoint|API base/i, "http://127.0.0.1:8001");
    type(/token/i, makeToken({ sub: "owner", organization_id: "org-1", permissions, exp: 4102444800 }));
    fireEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
    await screen.findByText("API connected");
  };
  const options = () => [...document.querySelectorAll(".quick-option b")].map(node => node.textContent);

  it("offers HR records first on an HR page and opens the employee form", async () => {
    await connect(["hr:employee:read", "hr:employee:write", "register:vacancy:read", "register:vacancy:write", "supplier:write"]);
    fireEvent.click(screen.getByRole("button", { name: "Recruitment" }));
    fireEvent.click(screen.getByRole("button", { name: /Create new/ }));
    expect(options()).toEqual(["Job vacancy", "Employee", "Supplier"]);
    fireEvent.click(screen.getByRole("button", { name: /Add a person and their job role/ }));
    const form = await screen.findByRole("form", { name: "Add employee" });
    await waitFor(() => expect(form.contains(document.activeElement)).toBe(true));
  });

  it("offers only what the account may create", async () => {
    await connect(["ar:customer:write"]);
    fireEvent.click(screen.getByRole("button", { name: /Create new/ }));
    expect(options()).toEqual(["Customer"]);
  });
});

describe("Add employee with a role", () => {
  const claims = { permissions: ["hr:employee:read", "hr:employee:write", "hr:employment:write", "organization:structure:read"] };
  const routes = {
    "GET /api/v1/administration/units": [{ id: "u1", name: "Engineering", unit_code: "ENG" }],
    "POST /api/v1/hr/employees": { id: "e1" }
  };
  const fill = async () => {
    const form = within(await screen.findByRole("form", { name: "Add employee" }));
    await form.findByRole("option", { name: "Engineering (ENG)" });
    type("First name", "Asha", form); type("Last name", "Rao", form); type("Employment type", "Employee", form);
    type("Hire date", "2026-01-05", form); type("Job role (optional)", "Engineer", form); type(/^Department/, "u1", form);
    fireEvent.click(form.getByRole("button", { name: /Add employee/ }));
  };

  it("saves the employee, then the role and department", async () => {
    const { api, writes } = stub(routes);
    render(<PeopleWorkspace name="People directory" api={api} claims={claims} connected />);
    await fill();
    await screen.findByText(/Employee created with the role Engineer/);
    expect(writes.map(([key]) => key)).toEqual(["POST /api/v1/hr/employees", "POST /api/v1/hr/employees/e1/employment-records"]);
    expect(writes[1][1]).toMatchObject({ position_title: "Engineer", department_id: "u1", status: "Active", effective_from: "2026-01-05" });
  });

  it("says so when the employee is saved but the role is not", async () => {
    const { api } = stub({ ...routes, "POST /api/v1/hr/employees/e1/employment-records": new Error("Not allowed") });
    render(<PeopleWorkspace name="People directory" api={api} claims={claims} connected />);
    await fill();
    await screen.findByText(/employee was created, but the role was not saved: Not allowed/);
  });
});

describe("Payables and receivables", () => {
  it("creates a purchase order from an approved request", async () => {
    const { api, writes } = stub({
      "GET /api/v1/ap/suppliers": [{ id: "s1", legal_name: "Acme", status: "Active" }, { id: "s2", legal_name: "Drafty", status: "Draft" }],
      "GET /api/v1/ap/purchase-requests": [{ id: "r1", title: "Chairs", currency: "USD", lines: [{ description: "Chair", quantity: "4", unit_of_measure: "pcs", estimated_unit_cost: "25.00" }] }]
    });
    const claims = { permissions: ["ap:po:read", "ap:po:write", "supplier:read", "procurement:request:read"] };
    const { container } = render(<PayablesPanel api={api} claims={claims} connected />);
    fireEvent.click(await screen.findByRole("button", { name: "New purchase order" }));
    const form = within(screen.getByRole("form", { name: "New purchase order" }));
    await form.findByRole("option", { name: "Acme" });
    await form.findByRole("option", { name: "Chairs" });
    expect(form.queryByRole("option", { name: "Drafty" })).toBeNull();
    type("Supplier", "s1", form); type(/^Purchase request/, "r1", form);
    expect(await axeViolations(container)).toEqual([]);
    fireEvent.click(form.getByRole("button", { name: "Save draft order" }));
    await screen.findByText(/Purchase order saved as Draft/);
    expect(writes[0]).toEqual(["POST /api/v1/ap/purchase-orders", { supplier_id: "s1", purchase_request_id: "r1", currency: "USD", notes: null,
      lines: [{ description: "Chair", quantity: "4", unit_of_measure: "pcs", unit_price: "25.00" }] }]);
  });

  it("picks receipts and matching invoices by name", async () => {
    const { api } = stub({
      "GET /api/v1/ar/customers": [{ id: "c1", legal_name: "Contoso" }],
      "GET /api/v1/ar/receipts": [{ id: "x1", reference: "UTR-1", customer_id: "c1", currency: "INR", unapplied_amount: "70.00" }],
      "GET /api/v1/ar/invoices": [
        { id: "i1", invoice_number: "INV-1", customer_id: "c1", currency: "INR", outstanding: "50.00", status: "Issued" },
        { id: "i2", invoice_number: "INV-2", customer_id: "c1", currency: "USD", outstanding: "50.00", status: "Issued" }]
    });
    render(<ReceivablesAdjustmentsPanel api={api} connected claims={{ permissions: ["ar:receipt:allocate", "ar:receipt:read", "ar:invoice:read", "ar:customer:read"] }} />);
    await screen.findByRole("option", { name: /UTR-1 - Contoso - 70.00 INR/ });
    type("Receipt", "x1");
    await waitFor(() => expect(screen.queryByRole("option", { name: /INV-2/ })).toBeNull());
    expect(screen.getByRole("option", { name: /INV-1 - Contoso/ })).toBeTruthy();
  });

  it("explains why the ageing report is unavailable", async () => {
    const { api } = stub({ "GET /api/v1/ar/aging": Object.assign(new Error("The organization time zone is not set."), { status: 409 }) });
    render(<ReceivablesControlsPanel api={api} connected claims={{ permissions: ["ar:invoice:read"] }} />);
    await screen.findByText(/time zone is not set.*Organization & entities/);
  });
});

describe("describeError", () => {
  it("turns API error bodies into sentences", () => {
    expect(describeError("Plain", 400)).toBe("Plain");
    expect(describeError({ code: "x", message: "Readable" }, 409)).toBe("Readable");
    for (const detail of [[{ loc: ["body", "due_date"], msg: "Field required" }], { code: "currency_mismatch" }, undefined]) expect(describeError(detail, 422)).not.toMatch(/[{}]|undefined/);
  });
});
