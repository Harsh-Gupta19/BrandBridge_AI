import { api } from "@/services/apiClient";
import type {
  AuthResponse,
  AuthUser,
  LoginRequest,
  LogoutResponse,
  RefreshRequest,
  RegisterRequest,
  TokenPair,
} from "./types";

// The five calls in docs AUTH_FLOW.md §3. Paths are relative to /api/v1.
export const authService = {
  login: (signal: AbortSignal, body: LoginRequest) =>
    api.post<AuthResponse>("/auth/login", body, { signal }),
  register: (signal: AbortSignal, body: RegisterRequest) =>
    api.post<AuthResponse>("/auth/register", body, { signal }),
  refresh: (refreshToken: string) =>
    api.post<TokenPair>("/auth/refresh", { refresh_token: refreshToken } satisfies RefreshRequest),
  logout: () => api.post<LogoutResponse>("/auth/logout"),
  me: (signal?: AbortSignal) => api.get<AuthUser>("/auth/me", { signal }),
};
