/**
 * Wait until the page has loaded and its fades and slides have ended, so an accessibility scan reads the real page in its real colours, and not
 * a loading placeholder or a half-faded frame. Spinners may keep turning. A page that still shows a placeholder after 15 s fails the test.
 */
export async function settled(page) {
  await page.waitForFunction(() => !document.querySelector(".skeleton, .page-skeleton, .signing-in"), null, { timeout: 15_000 });
  await page.waitForFunction(() => document.getAnimations().every(item => item.playState === "finished" || item.effect?.getComputedTiming().endTime === Infinity), null, { timeout: 5_000 });
}
