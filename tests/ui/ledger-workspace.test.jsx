import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import LedgerPanel from "../../src/LedgerWorkspace.jsx";
import { axeViolations } from "./helpers.js";

const router = routes => vi.fn(async (path, options = {}) => {
  const key = `${options.method || "GET"} ${path}`;
  if (!(key in routes)) throw new Error(`unexpected ${key}`);
  const r = routes[key];
  return typeof r === "function" ? r(options) : r;
});

const ACCOUNTS = [
  { id: "a1", code: "1000", name: "Cash", account_type: "asset", normal_balance: "debit", is_postable: true },
  { id: "a2", code: "3000", name: "Capital", account_type: "equity", normal_balance: "credit", is_postable: true },
];
const DRAFT = { id: "j1", journal_number: "JE-20261205-AB12", entry_date: "2026-12-05", description: "Opening", currency: "INR", total: "100.00", status: "Draft",
  reversed_by_id: null, reversal_of_id: null, lines: [{ account_id: "a1", debit: "100.00", credit: "0.00" }, { account_id: "a2", debit: "0.00", credit: "100.00" }] };
const TRIAL = { currencies: [{ currency: "INR", balanced: true, total_debit: "100.00", total_credit: "100.00",
  accounts: [{ account_id: "a1", code: "1000", name: "Cash", balance_debit: "100.00", balance_credit: "0.00" }, { account_id: "a2", code: "3000", name: "Capital", balance_debit: "0.00", balance_credit: "100.00" }] }] };
const ALL = ["gl:account:read", "gl:account:write", "gl:period:read", "gl:period:write", "gl:period:close", "gl:journal:read", "gl:journal:write", "gl:journal:post", "gl:journal:reverse", "gl:report:read"];
const base = { "GET /api/v1/gl/accounts": ACCOUNTS, "GET /api/v1/gl/periods": [{ id: "p1", code: "2026-12", start_date: "2026-12-01", end_date: "2026-12-31", status: "Open" }],
  "GET /api/v1/gl/journals": [DRAFT], "GET /api/v1/gl/trial-balance": TRIAL, "GET /api/v1/gl/posting-accounts": [], "GET /api/v1/gl/unposted-documents": [] };

describe("General ledger panel", () => {
  it("shows accounts, journals and a balanced trial balance and is accessible", async () => {
    const { container } = render(<LedgerPanel api={router(base)} claims={{ permissions: ALL }} connected />);
    expect(await screen.findByText("JE-20261205-AB12")).toBeInTheDocument();
    const tb = screen.getByRole("region", { name: "Trial balance" });
    expect(within(tb).getByText("INR - balanced")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Journals" })).getByText(/1000 Cash Dr 100.00; 3000 Capital Cr 100.00/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("posts a draft journal through the API", async () => {
    const api = router({ ...base, "POST /api/v1/gl/journals/j1/post": { ...DRAFT, status: "Posted" } });
    render(<LedgerPanel api={api} claims={{ permissions: ALL }} connected />);
    await userEvent.click(await screen.findByRole("button", { name: "Post" }));
    expect(await screen.findByText("Journal JE-20261205-AB12 posted.")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/v1/gl/journals/j1/post", expect.objectContaining({ method: "POST" }));
  });

  it("only saves a balanced journal", async () => {
    let sent;
    const api = router({ ...base, "POST /api/v1/gl/journals": options => { sent = JSON.parse(options.body); return { ...DRAFT, id: "j2" }; } });
    render(<LedgerPanel api={api} claims={{ permissions: ALL }} connected />);
    await userEvent.click(await screen.findByRole("button", { name: "New journal" }));
    await userEvent.type(screen.getByLabelText("Description"), "Capital");
    await userEvent.selectOptions(screen.getByLabelText("Account 1"), "a1");
    await userEvent.selectOptions(screen.getByLabelText("Account 2"), "a2");
    await userEvent.type(screen.getByLabelText("Debit 1"), "250");
    await userEvent.type(screen.getByLabelText("Credit 2"), "200");
    expect(screen.getByText(/not balanced/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Credit 2"));
    await userEvent.type(screen.getByLabelText("Credit 2"), "250");
    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(sent).toBeDefined());
    expect(sent.lines).toEqual([{ account_id: "a1", debit: "250", credit: "0" }, { account_id: "a2", debit: "0", credit: "250" }]);
  });

  it("hides write actions from a read-only user and explains a missing grant", async () => {
    const api = router(base);
    const { unmount } = render(<LedgerPanel api={api} claims={{ permissions: ["gl:journal:read", "gl:account:read"] }} connected />);
    expect(await screen.findByText("JE-20261205-AB12")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Post" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New journal" })).toBeNull();
    unmount();
    const none = router({});
    render(<LedgerPanel api={none} claims={{ permissions: [] }} connected />);
    expect(screen.getByText("General ledger not granted")).toBeInTheDocument();
    expect(none).not.toHaveBeenCalled();
  });
});
