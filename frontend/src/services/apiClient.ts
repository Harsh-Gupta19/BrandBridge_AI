import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";

import { env } from "@/config/env";
import { useAuthStore } from "@/features/auth/authStore";
import type { AccessToken } from "@/services/Auth/types";

const baseURL = `${env.apiBaseUrl}${env.apiPrefix}`;

// One shared axios instance. Add auth headers / interceptors here, not in pages.
// withCredentials lets the browser send and store the httpOnly refresh cookie on the
// cross-origin API (the cookie's path limits it to /auth/* requests).
export const api = axios.create({
  baseURL,
  withCredentials: true,
  headers: {
    Accept: "application/json",
  },
});

/** The header the API reads for "which role is this request acting in" (deps.get_active_role). */
export const ACTIVE_ROLE_HEADER = "X-Active-Role";

api.interceptors.request.use((config) => {
  const { accessToken, activeRole } = useAuthStore.getState();
  if (accessToken) config.headers.Authorization = `Bearer ${accessToken}`;
  // Every call says which role it acts in, so two tabs can work in different roles.
  if (activeRole) config.headers[ACTIVE_ROLE_HEADER] = activeRole;
  return config;
});

// A 401 on these means "wrong credentials" or "session over", not "access token expired".
const NO_REFRESH_PATHS = ["/auth/login", "/auth/register", "/auth/refresh"];

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean };

let refreshInFlight: Promise<string | null> | null = null;

async function requestAccessToken(): Promise<string | null> {
  try {
    // Plain axios, not `api`: this call must not pass through the interceptors below.
    const { data } = await axios.post<AccessToken>(`${baseURL}/auth/refresh`, undefined, {
      withCredentials: true,
    });
    useAuthStore.getState().setAccessToken(data.access_token);
    return data.access_token;
  } catch {
    // No cookie, or it expired: the session is over. Route guards redirect to login.
    useAuthStore.getState().clearSession();
    return null;
  }
}

/**
 * Exchanges the refresh cookie for a new access token. Resolves to the token, or null.
 * Concurrent callers share one request, so five failing queries cause one refresh.
 */
export function refreshAccessToken(): Promise<string | null> {
  refreshInFlight ??= requestAccessToken().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

// Expired access token: refresh once, then replay the request once.
api.interceptors.response.use(undefined, async (error: AxiosError) => {
  const original = error.config as RetriableConfig | undefined;
  const isAuthCall = NO_REFRESH_PATHS.some((path) => original?.url?.endsWith(path));
  if (error.response?.status !== 401 || !original || original._retried || isAuthCall) {
    if (error.response?.status === 401 && original?._retried)
      useAuthStore.getState().clearSession();
    throw error;
  }

  original._retried = true;
  const accessToken = await refreshAccessToken();
  if (!accessToken) throw error;

  original.headers.Authorization = `Bearer ${accessToken}`;
  return api(original);
});
