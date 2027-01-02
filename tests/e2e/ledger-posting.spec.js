import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Finance chooses the posting accounts, the approver approves them, and a customer invoice dated in a closed period asks for a ledger date.
const API = "http://127.0.0.1:8765";
const tokens = () => JSON.parse(readFileSync(".e2e/tokens.json", "utf8"));
test.skip(({ browserName }) => browserName !== "chromium", "changes the accounts of the shared test organization, so it runs once");

async function signIn(page, who) {
  await page.goto("/");
  await page.getByPlaceholder("https://api.your-domain.com").fill(API);
  await page.getByPlaceholder("Paste a development access token").fill(tokens()[who]);
  await page.getByRole("button", { name: /Connect with development token/ }).click();
  await expect(page.locator(".status-dot.online").first()).toBeAttached();
}
async function open(page, name) {
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible()) await menu.click();
  await page.locator("nav").getByRole("button", { name, exact: true }).click();
}

test("posting accounts are chosen, approved and used", async ({ page, request }, info) => {
  test.setTimeout(120_000);
  const call = async (who, method, path, data) => {
    const answer = await request.fetch(API + path, { method, data, headers: { Authorization: `Bearer ${tokens()[who]}` } });
    expect(answer.ok(), `${method} ${path}: ${await answer.text()}`).toBe(true);
    return answer.json();
  };
  const year = new Date().getFullYear(), stamp = Date.now().toString(36).toUpperCase();
  const code = name => `${name}-${stamp}`;
  for (const [name, account_type] of [["BANK", "asset"], ["RECV", "asset"], ["SALES", "income"]]) await call("role-finance", "POST", "/api/v1/gl/accounts", { code: code(name), name: `TEST DATA ${name}`, account_type });
  const old = await call("role-finance", "POST", "/api/v1/gl/periods", { code: `${year - 1}`, start_date: `${year - 1}-01-01`, end_date: `${year - 1}-12-31` });
  await call("role-finance", "POST", "/api/v1/gl/periods", { code: `${year}`, start_date: `${year}-01-01`, end_date: `${year + 1}-12-31` });
  await call("role-approver", "POST", `/api/v1/gl/periods/${old.id}/close`);

  await page.setViewportSize({ width: 375, height: 800 });
  await signIn(page, "role-finance");
  await open(page, "Accounting & reconciliation");
  const panel = page.getByRole("region", { name: "Posting accounts" });
  const area = panel.locator("details", { hasText: "Receivables" });
  await area.locator("summary").click();
  await area.getByRole("button", { name: "Set up" }).click();
  const form = page.getByRole("form", { name: "Posting accounts for Receivables" });
  await form.getByLabel("Post documents dated from").fill(`${year - 1}-01-01`);
  for (const [label, name] of [["Customer receivables", "RECV"], ["Sales (before tax)", "SALES"], ["Bank or cash received into", "BANK"]]) await form.getByLabel(label).selectOption({ label: `${code(name)} TEST DATA ${name}` });
  await page.screenshot({ path: info.outputPath("posting-accounts-375.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  expect(await form.evaluate(el => [...el.querySelectorAll("input,select")].filter(f => f.getBoundingClientRect().right > el.getBoundingClientRect().right).length)).toBe(0);
  await form.getByRole("button", { name: "Send for approval" }).click();
  await expect(area.locator("summary")).toContainText("Waiting for approval");

  await page.setViewportSize({ width: 1280, height: 900 });
  await signIn(page, "role-approver");
  await open(page, "Accounting & reconciliation");
  await area.getByLabel("Reason").fill("TEST DATA agreed");
  await area.getByRole("button", { name: "Approve" }).click();
  await expect(area.locator("summary")).toContainText("Posting since");
  await page.screenshot({ path: info.outputPath("posting-accounts-1280.png"), fullPage: true });

  const customer = await call("role-finance", "POST", "/api/v1/ar/customers", { legal_name: `TEST DATA Customer ${stamp}` });
  const invoice = await call("role-finance", "POST", "/api/v1/ar/invoices", { customer_id: customer.id, invoice_number: `INV-${stamp}`, currency: "INR", issue_date: `${year - 1}-12-20`, due_date: `${year + 1}-01-20`,
    lines: [{ description: "TEST DATA work", quantity: "1", unit_price: "250.00", tax_amount: "0" }] });
  await signIn(page, "role-approver");
  await open(page, "AR · Receivables");
  const row = page.locator("article", { hasText: `INV-${stamp}` });
  await row.getByRole("button", { expanded: false }).click();
  await row.getByLabel("Issue reason").fill("TEST DATA issue");
  await row.getByRole("button", { name: /Issue/ }).click();
  const question = page.getByRole("dialog", { name: "Choose a ledger date" });
  await expect(question).toContainText("is closed");
  await page.screenshot({ path: info.outputPath("ledger-date-1280.png") });
  await question.getByLabel("Ledger date").fill(`${year}-01-02`);
  await question.getByRole("button", { name: "Use this date" }).click();
  await expect(question).toBeHidden();
  await expect.poll(async () => (await call("role-approver", "GET", `/api/v1/gl/journals?source_id=${invoice.id}`)).map(j => [j.status, j.entry_date, j.total])).toEqual([["Posted", `${year}-01-02`, "250.00"]]);
});
