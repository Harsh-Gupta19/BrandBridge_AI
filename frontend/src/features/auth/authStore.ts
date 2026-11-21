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

// The role a dual-role account last switched to. It is a display preference, not a credential,
// so it may live in web storage: a reload then comes back on the same side instead of the
// account's first role. Written only when the user switches role.
const ROLE_KEY = "brandbridge.activeRole";

function rememberedRole(user: AuthUser): UserRole | null {
  try {
    const stored = localStorage.getItem(ROLE_KEY) as UserRole | null;
    return stored && user.roles.includes(stored) ? stored : null;
  } catch {
    return null;
  }
}

function rememberRole(role: UserRole) {
  try {
    localStorage.setItem(ROLE_KEY, role);
  } catch {
    // Storage blocked: the choice lasts until the page is reloaded.
  }
}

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
      activeRole: rememberedRole(user) ?? user.roles[0] ?? null,
    }),

  confirmUser: (user) => {
    const { activeRole } = get();
    set({
      status: "authenticated",
      user,
      activeRole:
        activeRole && user.roles.includes(activeRole)
          ? activeRole
          : (rememberedRole(user) ?? user.roles[0]),
    });
  },

  setAccessToken: (accessToken) => set({ accessToken }),

  clearSession: () => set({ status: "anonymous", user: null, accessToken: null, activeRole: null }),

  setActiveRole: (role) => {
    rememberRole(role);
    set({ activeRole: role });
  },
}));
