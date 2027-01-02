import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { settled } from "./settled.js";

// Real browser + real local API (SQLite via Alembic migrations): claim create -> document -> submit -> refresh -> independent
// approval -> history, plus customer create/status, and permission-gated navigation.
const API = "http://127.0.0.1:8765";
const tokens = () => JSON.parse(readFileSync(".e2e/tokens.json", "utf8"));
const unique = () => Math.random().toString(36).slice(2, 8);

/** Open a URL (as a fresh load or refresh would) and sign in on the connect screen without leaving that URL. */
async function openAs(page, path, who) {
  await page.goto(path);
  await page.getByPlaceholder("https://api.your-domain.com").fill(API);
  await page.getByPlaceholder("Paste a development access token").fill(tokens()[who]);
  await page.getByRole("button", { name: /Connect with development token/ }).click();
  await expect(page.getByText("API connected")).toBeVisible();
}
const sections = page => page.getByRole("navigation", { name: "Workforce finance sections" });

test("claim lifecycle: create, document, submit, survive refresh, independent approval and history", async ({ browser }) => {
  const description = `E2E taxi ${unique()}`;
  const claimant = await (await browser.newContext()).newPage();
  await openAs(claimant, "/workforce-finance/claims/new", "claimant");
  await expect(sections(claimant).getByText("Approvals")).toHaveCount(0);
  await claimant.getByLabel("Category code").fill("TRAVEL");
  await claimant.getByLabel("Description").fill(description);
  await claimant.getByLabel("Amount").fill("320.50");
  await claimant.getByRole("button", { name: "Save draft" }).click();
  await expect(claimant).toHaveURL(/\/workforce-finance\/claims\/[0-9a-f-]{36}$/);
  await expect(claimant.getByRole("heading", { name: description })).toBeVisible();
  const claimUrl = new URL(claimant.url()).pathname;

  await claimant.getByLabel("File name").fill("taxi.pdf");
  await claimant.getByLabel("Storage key").fill("private-object://receipts/taxi.pdf");
  await claimant.getByRole("button", { name: "Add document" }).click();
  await expect(claimant.getByText("taxi.pdf", { exact: true })).toBeVisible();
  await claimant.getByPlaceholder("Explain why this claim is ready for review").fill("Client visit complete");
  await claimant.getByRole("button", { name: "Submit" }).click();
  await expect(claimant.getByText("Submitted for independent review.")).toBeVisible();

  await claimant.reload();
  await expect(claimant).toHaveURL(new RegExp(`${claimUrl}$`));
  await openAs(claimant, claimUrl, "claimant");
  await expect(claimant.getByRole("heading", { name: description })).toBeVisible();
  await expect(claimant.getByText("Submitted for review")).toBeVisible();
  await expect(claimant.getByRole("button", { name: "Approve" })).toHaveCount(0);

  const approver = await (await browser.newContext()).newPage();
  await openAs(approver, "/workforce-finance/approvals", "approver");
  await approver.getByRole("link", { name: description }).click();
  await expect(approver).toHaveURL(/\/workforce-finance\/approvals\//);
  await approver.getByPlaceholder("Reason for your decision").fill("Receipt checked");
  await approver.getByRole("button", { name: "Approve" }).click();
  await expect(approver.getByText("Claim approved.")).toBeVisible();
  await expect(approver.getByText("Review decision: Approved")).toBeVisible();
  await settled(approver);
  const violations = (await new AxeBuilder({ page: approver }).withTags(["wcag2a", "wcag2aa"]).analyze()).violations.map(v => `${v.id}: ${v.nodes.length}`);
  expect(violations, "axe violations on claim detail").toEqual([]);

  await openAs(approver, "/workforce-finance/approvals?tab=history", "approver");
  await expect(approver.getByRole("link", { name: description })).toBeVisible();
});

test("customers: create, open by URL, change status with a reason", async ({ page }) => {
  const name = `E2E Customer ${unique()}`;
  await openAs(page, "/workforce-finance/customers/new", "approver");
  await page.getByLabel("Legal name").fill(name);
  await page.getByRole("button", { name: "Save customer" }).click();
  await expect(page).toHaveURL(/\/workforce-finance\/customers\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await page.getByPlaceholder("Reason for this change").fill("Credit review");
  await page.getByRole("button", { name: "Apply status" }).click();
  await expect(page.getByText("Status changed to On Hold.")).toBeVisible();
  await sections(page).getByText("Customers").click();
  await expect(page.getByRole("link", { name: new RegExp(name) })).toBeVisible();
});

test("a claimant who opens the approvals URL is not shown approval actions", async ({ page }) => {
  await openAs(page, "/workforce-finance/approvals", "claimant");
  await expect(page.getByText(/not available for your account/)).toBeVisible();
});
