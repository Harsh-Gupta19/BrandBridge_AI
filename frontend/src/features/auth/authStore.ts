import { create } from "zustand";

import type { AuthResponse, AuthUser, UserRole } from "@/services/Auth/types";

/**
 * - `loading`: app start; the refresh cookie (if any) hasn't been exchanged yet.
 * - `authenticated` / `anonymous`: decided.
 */
export type AuthStatus = "loading" | "authenticated" | "anonymous";

// Nothing here is written to web storage. The access token lives in memory only and
// the refresh token is an httpOnly cookie the page cannot read, so an injected script
// has no long-lived credential to steal. A reload gets a new access token from
// POST /auth/refresh (see session.ts).
type AuthState = {
  status: AuthStatus;
  user: AuthUser | null;
  accessToken: string | null;
  /** The role the UI is acting as. Defaults to the user's first role. */
  activeRole: UserRole | null;

  signIn: (response: AuthResponse) => void;
  /** After `/auth/me` confirms the session on startup. */
  confirmUser: (user: AuthUser) => void;
  /** After `/auth/refresh` returns a new access token. */
  setAccessToken: (accessToken: string) => void;
  clearSession: () => void;
  setActiveRole: (role: UserRole) => void;
};

export const useAuthStore = create<AuthState>((set, get) => ({
  status: "loading",
  user: null,
  accessToken: null,
  activeRole: null,

  signIn: ({ user, tokens }) =>
    set({
      status: "authenticated",
      user,
      accessToken: tokens.access_token,
      activeRole: user.roles[0] ?? null,
    }),

  confirmUser: (user) => {
    const { activeRole } = get();
    set({
      status: "authenticated",
      user,
      activeRole: activeRole && user.roles.includes(activeRole) ? activeRole : user.roles[0],
    });
  },

  setAccessToken: (accessToken) => set({ accessToken }),

  clearSession: () => set({ status: "anonymous", user: null, accessToken: null, activeRole: null }),

  setActiveRole: (role) => set({ activeRole: role }),
}));
