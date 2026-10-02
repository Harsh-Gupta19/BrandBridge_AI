export const env = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL,
  // Matches `api_v1_prefix` in backend/app/core/config.py.
  apiPrefix: import.meta.env.VITE_API_PREFIX,
  // In dev, MSW answers API calls the backend doesn't implement yet. Set VITE_API_MOCKS=false to hit the real backend.
  useApiMocks: import.meta.env.DEV && import.meta.env.VITE_API_MOCKS !== "false",
};
