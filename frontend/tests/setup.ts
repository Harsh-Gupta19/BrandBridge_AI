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

// React Router's data router builds Node's own Request with jsdom's AbortSignal, which Node's
// fetch refuses ("Expected signal to be an instance of AbortSignal"), so navigations in tests
// fail. Tests never cancel a navigation, so the signal is left out here.
const NodeRequest = globalThis.Request;
globalThis.Request = class extends NodeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    super(input, init?.signal ? { ...init, signal: undefined } : init);
  }
};
