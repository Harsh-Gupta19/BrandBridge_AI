import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without `globals`, so Testing Library can't register its own cleanup.
afterEach(cleanup);

// jsdom doesn't implement ResizeObserver; Radix primitives (checkbox, radio) need it to mount.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
