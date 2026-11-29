import { api } from "@/services/apiClient";
import type {
  AccessToken,
  AuthResponse,
  LoginRequest,
  LogoutResponse,
  MeResponse,
  RegisterRequest,
  SelfServiceRole,
} from "./types";

// The auth calls. Paths are relative to /api/v1. The refresh token rides in an
// httpOnly cookie that the browser attaches to /auth/* requests by itself.
export const authService = {
  login: (signal: AbortSignal, body: LoginRequest) =>
    api.post<AuthResponse>("/auth/login", body, { signal }),
  register: (signal: AbortSignal, body: RegisterRequest) =>
    api.post<AuthResponse>("/auth/register", body, { signal }),
  refresh: () => api.post<AccessToken>("/auth/refresh"),
  logout: () => api.post<LogoutResponse>("/auth/logout"),
  me: (signal?: AbortSignal) => api.get<MeResponse>("/auth/me", { signal }),
  /** Store the role chosen in the role switcher (users.active_role). */
  setActiveRole: (role: SelfServiceRole) =>
    api.put<MeResponse>("/auth/me/active-role", { role }),
};
