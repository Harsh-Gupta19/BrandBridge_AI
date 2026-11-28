import { create } from "zustand";

import type {
  AuthResponse,
  AuthUser,
  MeResponse,
  RoleProfileSummary,
  UserRole,
} from "@/services/Auth/types";

/**
 * - `loading`: app start; the refresh cookie (if any) hasn't been exchanged yet.
 * - `authenticated` / `anonymous`: decided.
 */
export type AuthStatus = "loading" | "authenticated" | "anonymous";

// Nothing here is written to web storage. The access token lives in memory only and
// the refresh token is an httpOnly cookie the page cannot read, so an injected script
// has no long-lived credential to steal. A reload gets a new access token from
// POST /auth/refresh (see session.ts). The active role survives a reload because the
// server stores it (users.active_role) and GET /auth/me returns it.
type AuthState = {
  status: AuthStatus;
  user: AuthUser | null;
  accessToken: string | null;
  /** The role the UI is acting as; sent as X-Active-Role on every request (apiClient). */
  activeRole: UserRole | null;
  /** One summary per held CREATOR / BRAND role, from GET /auth/me (the role switcher). */
  profiles: RoleProfileSummary[];

  signIn: (response: AuthResponse) => void;
  /** After `/auth/me` (or the active-role PUT) answers: the user, active role and profiles. */
  confirmUser: (me: AuthUser | MeResponse) => void;
  /** After `/auth/refresh` returns a new access token. */
  setAccessToken: (accessToken: string) => void;
  clearSession: () => void;
  /** Local only. `switchActiveRole` (session.ts) switches and stores it on the server. */
  setActiveRole: (role: UserRole) => void;
};

/** Until the server answers: CREATOR if held, else BRAND, else the first role (the API's own
 * default when no X-Active-Role is sent). */
export function defaultRole(roles: UserRole[]): UserRole | null {
  if (roles.includes("CREATOR")) return "CREATOR";
  if (roles.includes("BRAND")) return "BRAND";
  return roles[0] ?? null;
}

/** `candidate` while the user holds it, else the default. */
export function validRole(roles: UserRole[], candidate: UserRole | null | undefined) {
  return candidate && roles.includes(candidate) ? candidate : defaultRole(roles);
}

function plainUser({ id, email, roles, is_active }: AuthUser): AuthUser {
  return { id, email, roles, is_active };
}

export const useAuthStore = create<AuthState>((set, get) => ({
  status: "loading",
  user: null,
  accessToken: null,
  activeRole: null,
  profiles: [],

  signIn: ({ user, tokens }) =>
    set({
      status: "authenticated",
      user: plainUser(user),
      accessToken: tokens.access_token,
      activeRole: defaultRole(user.roles),
      profiles: [],
    }),

  confirmUser: (me) => {
    const fromServer = "active_role" in me;
    set({
      status: "authenticated",
      user: plainUser(me),
      // The server's choice when it sent one; otherwise keep ours while it's still valid.
      activeRole: validRole(me.roles, fromServer ? me.active_role : get().activeRole),
      profiles: fromServer ? me.profiles : get().profiles,
    });
  },

  setAccessToken: (accessToken) => set({ accessToken }),

  clearSession: () =>
    set({ status: "anonymous", user: null, accessToken: null, activeRole: null, profiles: [] }),

  setActiveRole: (role) => set({ activeRole: role }),
}));
