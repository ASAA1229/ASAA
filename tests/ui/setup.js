import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

// Workforce finance pages live in the URL; start every test at "/" like a fresh page load.
afterEach(() => { cleanup(); window.history.replaceState({}, "", "/"); });

HTMLCanvasElement.prototype.getContext = () => null;

// jsdom does not implement these; the portal does not need them to function.
if (!window.matchMedia) {
  window.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} });
}
