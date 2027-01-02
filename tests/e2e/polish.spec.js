import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { settled } from "./settled.js";

const API = "http://127.0.0.1:8765";
const tokens = () => JSON.parse(readFileSync(".e2e/tokens.json", "utf8"));
test.skip(({ browserName }) => browserName !== "chromium", "layout rules are the same in every browser");

async function signIn(page, who) {
  await page.goto("/");
  await page.getByPlaceholder("https://api.your-domain.com").fill(API);
  await page.getByPlaceholder("Paste a development access token").fill(tokens()[who]);
  await page.getByRole("button", { name: /Connect with development token/ }).click();
  await expect(page.locator(".status-dot.online").first()).toBeAttached();
}
async function open(page, name) {
  if (name === "Settings") {
    await page.getByRole("button", { name: "Settings and account" }).click();
    await page.getByRole("button", { name: "All settings" }).click();
    await page.waitForLoadState("networkidle");
    return;
  }
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible()) await menu.click();
  await page.locator("nav .nav-item").filter({ has: page.getByText(name, { exact: true }) }).click();
  await page.waitForLoadState("networkidle");
}
const smallText = page => page.evaluate(() => [...document.querySelectorAll("body *")].filter(node => node.offsetParent && [...node.childNodes].some(child => child.nodeType === 3 && child.textContent.trim()))
  .filter(node => { const size = parseFloat(getComputedStyle(node).fontSize); return size > 0 && size < 12; }).map(node => node.outerHTML.slice(0, 80)));

// Contrast, names, roles and the smallest text size on the pages people use most, at desktop and phone width.
const PAGES = { "role-employee": ["Overview", "My work", "Settings", "Timesheets"], "role-hr": ["People directory", "Attendance & shifts", "Compensation & payroll", "Recruitment"],
  "role-finance": ["Overview", "AR · Receivables", "AP · Payables", "Accounting & reconciliation"], "role-owner": ["Logins & roles", "Identity & access"], "role-approver": ["Reports & dashboards", "Governance"] };
for (const width of [1280, 375, 320]) for (const [role, names] of Object.entries(PAGES)) {
  test(`${role} pages are readable at ${width}px`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 800 });
    await signIn(page, role);
    for (const name of names) {
      await open(page, name);
      await page.waitForTimeout(300); // the phone menu slides away
      await settled(page);
      expect(await smallText(page), `${name}: text under 12 px`).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${name} is wider than the screen`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(violations.map(v => `${v.id}: ${v.nodes.map(node => node.target.join(" ")).slice(0, 5).join(" | ")}`), name).toEqual([]);
    }
  });
}

for (const width of [1280, 375, 320]) test(`the settings menu fits and is accessible at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 800 });
  await signIn(page, "role-employee");
  const icon = page.getByRole("button", { name: "Settings and account" }), card = page.locator(".settings-card");
  if (width === 1280) {
    await icon.hover(); // pointing at the icon is enough with a mouse
    await expect(card).toBeVisible();
    await page.mouse.move(400, 500);
    await expect(card).toHaveCount(0);
  }
  await icon.click();
  const box = await card.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(width);
  await settled(page);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(v => v.id)).toEqual([]);
  await page.screenshot({ path: `test-results/settings-menu-${width}.png` });
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: /Connect with development token/ })).toBeVisible();
});

test("the phone menu closes with Escape or a tap beside it, and is out of the way when closed", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await signIn(page, "role-employee");
  const menu = page.getByRole("button", { name: "Open navigation" }), close = page.getByRole("button", { name: "Close navigation" });
  await expect(close).toBeHidden(); // hidden, so the keyboard does not walk through an invisible menu
  await menu.click();
  await expect(close).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(close).toBeHidden();
  await expect(menu).toBeFocused();
  await menu.click();
  await page.mouse.click(350, 500);
  await expect(close).toBeHidden();
});

test("the help, waiting and page lists are accessible dialogs", async ({ page }) => {
  await signIn(page, "role-finance");
  await open(page, "AR · Receivables");
  for (const name of ["Help with this page", /^Waiting for you/, "On this page"]) {
    await page.getByRole("button", { name }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await settled(page);
    const { violations } = await new AxeBuilder({ page }).include(".modal").analyze();
    expect(violations.map(v => v.id)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "On this page" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Disputes" }).click();
  await expect(page.getByRole("heading", { name: "Disputes" })).toBeInViewport();
});

test("each page has its own address, Back returns to the one before, and nothing moves with reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await signIn(page, "role-hr");
  await open(page, "Recruitment");
  await expect(page).toHaveURL(/\?page=recruitment$/);
  await open(page, "People directory");
  await expect(page).toHaveURL(/\?page=people-directory$/);
  // Reduced motion shortens every movement to 0.01 ms instead of removing it, so new rows may still be listed for one frame.
  const moving = await page.evaluate(() => document.getAnimations().map(item => ({ name: item.animationName || item.transitionProperty || "script", ms: item.effect.getComputedTiming().activeDuration })));
  expect(moving.filter(item => item.ms > 1)).toEqual([]);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "Recruitment" })).toBeVisible();
});

test("a page file that cannot be loaded says so and works again after Try again", async ({ browser }) => {
  const context = await browser.newContext({ serviceWorkers: "block" }); // the request must reach the blocked route
  const page = await context.newPage();
  let blocked = true;
  await page.route(/\/assets\/RegisterWorkspace-.*\.js/, route => blocked ? route.abort() : route.continue());
  await signIn(page, "role-hr");
  const entry = page.locator("nav .nav-item").filter({ has: page.getByText("Recruitment", { exact: true }) });
  await entry.click();
  const retry = page.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  blocked = false;
  await retry.click();
  await expect(retry).toBeHidden();
  await expect(page.getByRole("heading", { level: 1, name: "Recruitment" })).toBeVisible();
  await context.close();
});
