import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";

import { env } from "@/config/env";
import { useAuthStore } from "@/features/auth/authStore";
import type { TokenPair } from "@/services/Auth/types";

const baseURL = `${env.apiBaseUrl}${env.apiPrefix}`;

// One shared axios instance. Add auth headers / interceptors here, not in pages.
export const api = axios.create({
  baseURL,
  headers: {
    Accept: "application/json",
  },
});

api.interceptors.request.use((config) => {
  const { accessToken } = useAuthStore.getState();
  if (accessToken) config.headers.Authorization = `Bearer ${accessToken}`;
  return config;
});

// A 401 on these means "wrong credentials" or "session over", not "access token expired".
const NO_REFRESH_PATHS = ["/auth/login", "/auth/register", "/auth/refresh"];

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean };

let refreshInFlight: Promise<string | null> | null = null;

/** Exchanges the refresh token for a new pair. Resolves to the new access token, or null. */
async function refreshAccessToken(): Promise<string | null> {
  const { refreshToken, setTokens, clearSession } = useAuthStore.getState();
  if (!refreshToken) {
    clearSession();
    return null;
  }
  try {
    // Plain axios, not `api`: this call must not pass through the interceptors below.
    const { data } = await axios.post<TokenPair>(`${baseURL}/auth/refresh`, {
      refresh_token: refreshToken,
    });
    setTokens(data);
    return data.access_token;
  } catch {
    // Refresh token expired or revoked: the session is over. Route guards redirect to login.
    clearSession();
    return null;
  }
}

// Expired access token: refresh once, then replay the request once.
// Concurrent 401s share one refresh, so five failing queries cause one refresh and five replays.
api.interceptors.response.use(undefined, async (error: AxiosError) => {
  const original = error.config as RetriableConfig | undefined;
  const isAuthCall = NO_REFRESH_PATHS.some((path) => original?.url?.endsWith(path));
  if (error.response?.status !== 401 || !original || original._retried || isAuthCall) {
    if (error.response?.status === 401 && original?._retried)
      useAuthStore.getState().clearSession();
    throw error;
  }

  original._retried = true;
  refreshInFlight ??= refreshAccessToken().finally(() => {
    refreshInFlight = null;
  });
  const accessToken = await refreshInFlight;
  if (!accessToken) throw error;

  original.headers.Authorization = `Bearer ${accessToken}`;
  return api(original);
});
