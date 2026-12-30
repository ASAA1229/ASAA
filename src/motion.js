// Movement is decoration: it uses opacity and transform only, never waits for anything, and is left out when the person asked for less.
export const prefersReducedMotion = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Let a page that just appeared slide in. The page can be used from the first moment. */
export function slideIn(node) {
  if (!node?.animate || prefersReducedMotion()) return null;
  return node.animate([{ opacity: .35, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 180, easing: "cubic-bezier(.2,.7,.3,1)" });
}
