/**
 * VITE_API_MOCKS (dev only):
 * - "true": creator, brand, campaign and social-connection calls are answered by in-browser mocks.
 * - "brands": only brand and campaign calls are mocked (their backend isn't built yet); creator
 *   and social-connection calls — including real Instagram/YouTube sign-in — go to the backend.
 * - anything else: everything goes to the backend.
 */
const mockSetting = import.meta.env.DEV ? import.meta.env.VITE_API_MOCKS : undefined;

export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL,
  // Matches `api_v1_prefix` in backend/app/core/config.py.
  apiPrefix: import.meta.env.VITE_API_PREFIX,
  /** Some calls are answered by the in-browser mocks (see mocks/browser.ts). */
  useApiMocks: mockSetting === "true" || mockSetting === "brands",
  /** Social connections (and creator profiles) are mocked: no real sign-in happens. */
  mockSocial: mockSetting === "true",
};
