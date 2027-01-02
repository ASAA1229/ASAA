import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { settled } from "./settled.js";

// The whole path against the live local API: notice, request by the person, legal hold, second person, erasure. At desktop and phone width.
const API = "http://127.0.0.1:8765";
const tokens = () => JSON.parse(readFileSync(".e2e/tokens.json", "utf8"));
test.skip(({ browserName }) => browserName !== "chromium", "runs once");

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
async function fits(page, label) {
  await settled(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${label} is wider than the screen`).toBeLessThanOrEqual(0);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"]).analyze();
  expect(results.violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).slice(0, 4).join(" | ")}`), `axe on ${label}`).toEqual([]);
}

for (const [width, height] of [[1280, 800], [375, 800]]) {
  test(`privacy notice, legal hold and erasure at ${width}px`, async ({ page, request }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height });
    const stamp = `${width}${Date.now().toString(36)}`, name = `Leaver ${stamp}`;
    const call = async (who, method, path, data) => {
      const answer = await request.fetch(API + path, { method, data, headers: { Authorization: `Bearer ${tokens()[who]}` } });
      expect(answer.ok(), `${method} ${path}: ${await answer.text()}`).toBe(true);
      return answer.json();
    };

    // The owner publishes a new version; everybody is asked to read it. An earlier run may have left one the owner has not confirmed.
    const { notice: earlier } = await call("privacy-owner", "GET", "/api/v1/privacy/notice");
    if (earlier) await call("privacy-owner", "POST", "/api/v1/privacy/notice/accept", { notice_id: earlier.id });
    await signIn(page, "privacy-owner");
    await open(page, "Privacy & data retention");
    const text = page.getByRole("form", { name: "Privacy notice" });
    await text.getByLabel("Text").fill(`TEST DATA notice ${stamp}. What we store about you, and why.`);
    await text.getByRole("button", { name: "Save draft" }).click();
    await page.getByLabel("I have reviewed this text for the organization").check();
    await page.getByRole("button", { name: /^Publish version/ }).click();
    await expect(page.getByText("Published. Everybody is asked to read it.")).toBeVisible();
    await signIn(page, "privacy-employee");
    const dialog = page.getByRole("dialog", { name: "Privacy notice for employees" });
    await expect(dialog.getByText(`TEST DATA notice ${stamp}`, { exact: false })).toBeVisible();
    await fits(page, "the notice");
    await dialog.getByRole("button", { name: "I have read this notice" }).click();
    await expect(dialog).toBeHidden();
    await signIn(page, "privacy-employee");
    await page.waitForLoadState("networkidle");
    await expect(dialog).toBeHidden(); // confirmed once, not asked again

    // HR records an erasure for someone who never started, and places a hold.
    const person = await call("privacy-hr", "POST", "/api/v1/hr/employees", { first_name: "TEST", last_name: name, work_email: `${stamp}@example.test`, employment_type: "Employee" });
    await signIn(page, "privacy-hr");
    await page.getByRole("dialog").getByRole("button", { name: "Later" }).click();
    await open(page, "Privacy & data retention");
    const form = page.getByRole("form", { name: "Personal-data request" });
    await expect(form.locator(`option[value="${person.id}"]`)).toBeAttached(); // the list of people has loaded
    for (const [kind, button] of [["erasure", "Send for approval"], ["hold", "Place hold"]]) {
      await form.getByLabel("Person").selectOption(person.id);
      await form.getByLabel("What is needed").selectOption(kind);
      await form.getByLabel(/Reason|Details/).fill("TEST DATA reason");
      await form.getByRole("button", { name: button }).click();
      await expect(form.getByLabel("Person")).toHaveValue("");
    }
    await fits(page, "the privacy page");

    // The approver sees the hold, releases it and approves.
    await signIn(page, "privacy-approver");
    await page.getByRole("dialog").getByRole("button", { name: "Later" }).click();
    await open(page, "Privacy & data retention");
    const who = `Erasure, TEST ${name}`;
    await page.getByRole("button", { name: `Show what happens: ${who}` }).click();
    await expect(page.getByText("A legal hold is active for this person.")).toBeVisible();
    await page.getByLabel(`Answer for ${who}`).fill("Checked with the person");
    await page.getByRole("button", { name: `Approve and erase: ${who}` }).click();
    await expect(page.getByText(/This cannot be erased now. A legal hold is active/)).toBeVisible();
    await page.getByLabel(`Reason to release the hold on TEST ${name}`).fill("Case closed");
    await page.getByRole("button", { name: `Release the hold on TEST ${name}` }).click();
    await expect(page.getByText("Hold released.")).toBeVisible();
    await page.getByRole("button", { name: `Approve and erase: ${who}` }).click();
    await expect(page.getByText(/The data was erased/)).toBeVisible();
    const erased = `Erased person ${person.id.slice(0, 8)}`;
    await page.getByRole("button", { name: `Show what was done: Erasure, ${erased}` }).click();
    await expect(page.getByRole("region", { name: `Erasure of ${erased}` }).getByText("Name, e-mail, phone and employee code")).toBeVisible();
    await fits(page, "the result of an erasure");
    const after = (await call("privacy-hr", "GET", "/api/v1/hr/employees?limit=200")).find(row => row.id === person.id);
    expect([after.first_name, after.work_email]).toEqual(["Erased", null]);
  });
}
