import { create } from "zustand";

import type { AuthResponse, AuthUser, TokenPair, UserRole } from "@/services/Auth/types";

import { authStorage } from "./authStorage";

/**
 * - `loading`: a stored session exists but `GET /auth/me` hasn't confirmed it yet.
 * - `authenticated` / `anonymous`: decided.
 */
export type AuthStatus = "loading" | "authenticated" | "anonymous";

type AuthState = {
  status: AuthStatus;
  user: AuthUser | null;
  accessToken: string | null;
  refreshToken: string | null;
  /** The role the UI is acting as. Defaults to the user's first role. */
  activeRole: UserRole | null;

  signIn: (response: AuthResponse, remember: boolean) => void;
  /** After `/auth/me` confirms a stored session. */
  confirmUser: (user: AuthUser) => void;
  /** After `/auth/refresh` returns a new pair. */
  setTokens: (tokens: TokenPair) => void;
  clearSession: () => void;
  setActiveRole: (role: UserRole) => void;
};

const stored = authStorage.read();

export const useAuthStore = create<AuthState>((set, get) => ({
  status: stored ? "loading" : "anonymous",
  user: stored?.user ?? null,
  accessToken: stored?.accessToken ?? null,
  refreshToken: stored?.refreshToken ?? null,
  activeRole: stored?.user.roles[0] ?? null,

  signIn: ({ user, tokens }, remember) => {
    authStorage.write(
      { user, accessToken: tokens.access_token, refreshToken: tokens.refresh_token },
      remember,
    );
    set({
      status: "authenticated",
      user,
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
      activeRole: user.roles[0] ?? null,
    });
  },

  confirmUser: (user) => {
    const { accessToken, refreshToken, activeRole } = get();
    if (accessToken && refreshToken) authStorage.write({ user, accessToken, refreshToken });
    set({
      status: "authenticated",
      user,
      activeRole: activeRole && user.roles.includes(activeRole) ? activeRole : user.roles[0],
    });
  },

  setTokens: (tokens) => {
    const { user } = get();
    if (user) {
      authStorage.write({
        user,
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
      });
    }
    set({ accessToken: tokens.access_token, refreshToken: tokens.refresh_token });
  },

  clearSession: () => {
    authStorage.clear();
    set({
      status: "anonymous",
      user: null,
      accessToken: null,
      refreshToken: null,
      activeRole: null,
    });
  },

  setActiveRole: (role) => set({ activeRole: role }),
}));
