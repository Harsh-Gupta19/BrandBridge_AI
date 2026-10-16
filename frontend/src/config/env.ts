export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL,
  // Matches `api_v1_prefix` in backend/app/core/config.py.
  apiPrefix: import.meta.env.VITE_API_PREFIX,
  // The backend implements every endpoint the app calls. Set VITE_API_MOCKS=true in dev to answer
  // creator and social-connection calls from the in-browser mocks instead (offline work, demos).
  useApiMocks: import.meta.env.DEV && import.meta.env.VITE_API_MOCKS === "true",
};
