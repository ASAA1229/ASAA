import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import LedgerPosting from "../../src/LedgerPosting.jsx";
import { PostingDateForm, needsPostingDate } from "../../src/PostingDate.jsx";
import { axeViolations } from "./helpers.js";

const ACCOUNTS = [["a1", "1000", "Bank", "asset"], ["a2", "2200", "Owed to staff", "liability"], ["a3", "5100", "Staff costs", "expense"], ["a4", "5110", "Travel", "expense"]]
  .map(([id, code, name, account_type]) => ({ id, code, name, account_type, is_postable: true, is_active: true }));
const KEYS = [{ key: "expenses", label: "Employee expenses", account_types: ["expense", "asset"], required: true, detail: "expense category" },
  { key: "employee_payable", label: "Owed to employees for expenses", account_types: ["liability"], required: true, detail: null },
  { key: "bank", label: "Bank or cash paid from", account_types: ["asset", "liability"], required: true, detail: null }];
const PROFILE = { id: "p1", area: "expense", start_date: "2027-01-01", status: "Approved", created_by: "maker",
  accounts: [{ key: "bank", detail: "", account_id: "a1" }, { key: "expenses", detail: "TRAVEL", account_id: "a4" }] };
const area = extra => [{ area: "expense", label: "Expense claims", keys: KEYS, active: null, pending: null, ...extra }];
const MAKER = { sub: "maker", permissions: ["gl:account:read", "gl:account:write", "gl:journal:read"] };
const CHECKER = { sub: "checker", permissions: ["gl:account:read", "gl:journal:read", "gl:journal:post"] };
const DOC = { source_event: "ap_invoice.approved", source_id: "i1", document: "Supplier invoice", reference: "INV-1", document_date: "2027-01-01", currency: "INR", total: "118.00", problem: null };

function setup({ areas = area(), waiting = [], claims = MAKER, answers = {} } = {}) {
  const api = vi.fn(async (path, options = {}) => {
    if (options.method === "POST") { const r = answers[path]; if (r instanceof Error) throw r; return r || {}; }
    return path.endsWith("posting-accounts") ? areas : waiting;
  });
  const onPosted = vi.fn();
  return { api, onPosted, ...render(<LedgerPosting api={api} claims={claims} accounts={ACCOUNTS} onPosted={onPosted}/>) };
}
const sent = (api, path) => api.mock.calls.filter(([p, o]) => p === path && o?.method === "POST").map(([, o]) => JSON.parse(o.body));

describe("posting accounts", () => {
  it("offers only fitting accounts and sends the choice for approval, with an own account for one category", async () => {
    const { api, container } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Set up" }));
    const bank = screen.getByLabelText("Bank or cash paid from");
    expect(within(bank).queryByText("5100 Staff costs")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Employee expenses"), "a3");
    await userEvent.selectOptions(screen.getByLabelText("Owed to employees for expenses"), "a2");
    await userEvent.selectOptions(bank, "a1");
    await userEvent.click(screen.getByRole("button", { name: "Own account for one expense category" }));
    await userEvent.type(screen.getByLabelText("Expense category 1"), "travel");
    await userEvent.selectOptions(screen.getByLabelText("Own account 1"), "a4");
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Send for approval" }));
    expect(await screen.findByText(/A second person approves it/)).toBeInTheDocument();
    const [body] = sent(api, "/api/v1/gl/posting-accounts/expense");
    expect(body.accounts).toEqual(expect.arrayContaining([{ key: "expenses", account_id: "a3" }, { key: "expenses", detail: "travel", account_id: "a4" }]));
  });

  it("lets a second person approve with a reason, and the proposer only withdraw", async () => {
    const areas = area({ pending: { ...PROFILE, status: "Pending Approval" } });
    const { api, unmount } = setup({ areas, claims: CHECKER });
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a short reason first.");
    await userEvent.type(screen.getByLabelText("Reason"), "Agreed policy");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(sent(api, "/api/v1/gl/posting-accounts/p1/review")).toEqual([{ decision: "approve", reason: "Agreed policy" }]));
    unmount();
    setup({ areas, claims: { ...MAKER, permissions: [...MAKER.permissions, "gl:journal:post"] } });
    expect(await screen.findByRole("button", { name: "Withdraw proposal" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("lists documents that are not in the ledger and posts them", async () => {
    const { api, onPosted } = setup({ areas: area({ active: PROFILE }), claims: CHECKER, waiting: [DOC, { ...DOC, source_id: "i2", reference: "INV-2" }, { ...DOC, source_id: "i3", problem: "Calculate the run again." }] });
    expect(await screen.findByText("Calculate the run again.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Post all 2" }));
    await waitFor(() => expect(sent(api, "/api/v1/gl/unposted-documents/post").map(b => b.source_id)).toEqual(["i1", "i2"]));
    expect(onPosted).toHaveBeenCalled();
  });

  it("keeps the reason visible when posting is refused, and shows a failed load", async () => {
    const { unmount } = setup({ claims: CHECKER, waiting: [DOC], answers: { "/api/v1/gl/unposted-documents/post": new Error("No ledger account is chosen") } });
    await userEvent.click(await screen.findByRole("button", { name: "Post" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No ledger account is chosen");
    unmount();
    render(<LedgerPosting api={async () => { throw new Error("Server is away"); }} claims={MAKER} accounts={[]}/>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server is away");
  });

  it("asks nothing of the API that the role may not read", async () => {
    const { api } = setup({ claims: { sub: "x", permissions: ["gl:journal:read"] } });
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/v1/gl/unposted-documents"));
    expect(api).not.toHaveBeenCalledWith("/api/v1/gl/posting-accounts");
    expect(screen.queryByRole("region", { name: "Posting accounts" })).toBeNull();
  });
});

describe("ledger date question", () => {
  it("is asked only for the steps that accept another date", () => {
    expect(needsPostingDate("/api/v1/ap/supplier-invoices/i1/review", { code: "period_closed" })).toBe(true);
    expect(needsPostingDate("/api/v1/ap/payment-batches/b1/record-payment", { code: "period_closed" })).toBe(false);
    expect(needsPostingDate("/api/v1/ar/receipts", { code: "currency_mismatch" })).toBe(false);
    expect(needsPostingDate("/api/v1/ar/receipts", "text")).toBe(false);
  });
  it("answers with the date, or with nothing when cancelled", async () => {
    const onAnswer = vi.fn();
    render(<PostingDateForm message="The period is closed." onAnswer={onAnswer}/>);
    await userEvent.click(screen.getByRole("button", { name: "Use this date" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onAnswer.mock.calls[0][0]).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(onAnswer.mock.calls[1][0]).toBeNull();
  });
});
