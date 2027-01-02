import "@testing-library/jest-dom/vitest";
import { afterEach, beforeAll } from "vitest";
import { cleanup } from "@testing-library/react";

// Pages arrive as separate files. The page tests are about the pages, so these are fetched once up front; smooth-navigation.test.jsx covers the waiting.
import { MODULE_GROUPS } from "../../src/workspaces/registry.js";
import { preloadPage } from "../../src/lazyPages.jsx";
beforeAll(() => Promise.all(MODULE_GROUPS.flatMap(group => group.items).map(item => preloadPage(item.name))));

// Workforce finance pages live in the URL; start every test at "/" like a fresh page load.
afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

HTMLCanvasElement.prototype.getContext = () => null;

// jsdom does not implement these; the portal does not need them to function.
if (!window.matchMedia) {
  window.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
}
