/**
 * Wait until fades and slides have ended, so an accessibility scan reads the real colours and not a half-faded frame.
 * Endless animations (loading placeholders, spinners) are not waited for. Anything else that does not end within 5 s fails the test.
 */
export async function settled(page) {
  await page.waitForFunction(() => document.getAnimations().every(item => item.playState === "finished" || item.effect?.getComputedTiming().endTime === Infinity), null, { timeout: 5_000 });
}
