import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Every role that can be given out opens each page of its own menu. The API must not refuse anything a shown page asks for.
const API = "http://127.0.0.1:8765";
const tokens = () => JSON.parse(readFileSync(".e2e/tokens.json", "utf8"));
// One browser is enough: the page layout in the others is covered by responsive.spec.js, and each test account can be linked to one employee only.
test.skip(({ browserName }) => browserName !== "chromium", "runs once");
const ROLES = ["employee", "manager", "hr", "receivables", "payables", "finance", "approver"];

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

for (const [width, height] of [[1280, 800], [375, 800]]) {
  for (const role of ROLES) {
    test(`${role} opens every page of the menu at ${width}px`, async ({ page }) => {
      test.setTimeout(120_000);
      await page.setViewportSize({ width, height });
      const refused = [], broken = [];
      page.on("response", r => { if (r.url().startsWith(API) && [401, 403, 404, 422, 500].includes(r.status())) refused.push(`${r.status()} ${new URL(r.url()).pathname}`); });
      page.on("pageerror", e => broken.push(e.message));
      await signIn(page, `role-${role}`);
      const names = await page.locator("nav .nav-item span").allTextContents();
      expect(names).toContain("My work");
      for (const name of names) {
        await open(page, name);
        await expect(page.locator(".crumb strong")).toHaveText(name);
        await page.waitForLoadState("networkidle");
        expect(refused.splice(0), `${role}: ${name}`).toEqual([]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${role}: ${name} is wider than the screen`).toBeLessThanOrEqual(0);
      }
      expect(broken).toEqual([]);
    });
  }
}

test("from hiring to a manager's decision", async ({ page, request }) => {
  const stamp = Date.now().toString(36);
  const call = async (who, method, path, data) => {
    const answer = await request.fetch(API + path, { method, data, headers: { Authorization: `Bearer ${tokens()[who]}` } });
    expect(answer.ok(), `${method} ${path}: ${await answer.text()}`).toBe(true);
    return answer.json();
  };
  // Three people would sign in through the identity provider; here their accounts are linked directly.
  const manager = await call("role-hr", "POST", "/api/v1/hr/employees", { first_name: "TEST", last_name: `Manager ${stamp}`, employment_type: "Employee" });
  await call("role-owner", "PUT", "/api/v1/identity-sync/links", { employee_id: manager.id, subject: "role-manager" });

  await signIn(page, "role-hr");
  await open(page, "People directory");
  const form = page.getByRole("form", { name: "Add employee" });
  await form.getByLabel("First name").fill("TEST");
  await form.getByLabel("Last name").fill(`Clerk ${stamp}`);
  await form.getByLabel("Work email").fill(`clerk-${stamp}@example.test`);
  await form.getByLabel("Employment type").selectOption("Employee");
  await form.getByLabel("Job role (optional)").fill("Accounts Payable Clerk");
  await form.getByLabel("Reports to (optional)").selectOption({ label: `TEST Manager ${stamp}` });
  await expect(form.getByLabel("Login and pages")).toHaveValue("payables");
  await form.getByRole("button", { name: "Add employee" }).click();
  await expect(page.getByText(/waits for the owner's approval/)).toBeVisible();

  await signIn(page, "role-owner");
  await open(page, "Logins & roles");
  const row = page.getByRole("row", { name: new RegExp(`Clerk ${stamp}`) });
  await row.getByRole("button", { name: /^Approve/ }).click();
  await expect(row.getByText("Approved", { exact: true })).toBeVisible(); // automatic invitations are off here, so it waits

  const clerk = (await call("role-hr", "GET", "/api/v1/hr/employees?limit=200")).find(e => e.last_name === `Clerk ${stamp}`);
  await call("role-owner", "PUT", "/api/v1/identity-sync/links", { employee_id: clerk.id, subject: "role-payables" });
  await signIn(page, "role-payables");
  await open(page, "My work");
  await expect(page.getByText(`TEST Manager ${stamp}`)).toBeVisible();
  const leave = page.getByRole("form", { name: "Request leave" });
  const soon = new Date(Date.now() + 20 * 864e5).toISOString().slice(0, 10);
  await leave.getByLabel("Leave type").fill("Annual");
  await leave.getByLabel("First day").fill(soon);
  await leave.getByLabel("Last day").fill(soon);
  await leave.getByRole("button", { name: "Request leave" }).click();
  await expect(page.getByText("Leave requested. It now waits for a decision.")).toBeVisible();

  await signIn(page, "role-manager");
  await open(page, "My team");
  await page.getByRole("button", { name: `Approve leave of TEST Clerk ${stamp}` }).click();
  await expect(page.getByText(`Leave of TEST Clerk ${stamp} approved.`)).toBeVisible();
});
