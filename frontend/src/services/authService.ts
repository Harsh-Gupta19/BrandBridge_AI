import { api } from "@/services/apiClient";
import type { AuthResponse, LoginRequest, RegisterRequest } from "@/types/auth";

export const authService = {
  login: (signal: AbortSignal, body: LoginRequest) =>
    api.post<AuthResponse>("/auth/login", body, { signal }),
  register: (signal: AbortSignal, body: RegisterRequest) =>
    api.post<AuthResponse>("/auth/register", body, { signal }),
};
