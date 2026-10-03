import { api } from "@/services/apiClient";
import type {
  AccessToken,
  AuthResponse,
  AuthUser,
  LoginRequest,
  LogoutResponse,
  RegisterRequest,
} from "./types";

// The five auth calls. Paths are relative to /api/v1. The refresh token rides in an
// httpOnly cookie that the browser attaches to /auth/* requests by itself.
export const authService = {
  login: (signal: AbortSignal, body: LoginRequest) =>
    api.post<AuthResponse>("/auth/login", body, { signal }),
  register: (signal: AbortSignal, body: RegisterRequest) =>
    api.post<AuthResponse>("/auth/register", body, { signal }),
  refresh: () => api.post<AccessToken>("/auth/refresh"),
  logout: () => api.post<LogoutResponse>("/auth/logout"),
  me: (signal?: AbortSignal) => api.get<AuthUser>("/auth/me", { signal }),
};
