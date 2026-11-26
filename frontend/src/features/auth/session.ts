import { toast } from "sonner";

import { queryClient } from "@/app/queryClient";
import { trans } from "@/i18n";
import { authService } from "@/services/Auth/authService";
import type { AuthResponse, MeResponse, SelfServiceRole } from "@/services/Auth/types";
import { refreshAccessToken } from "@/services/apiClient";

import { useAuthStore } from "./authStore";

/**
 * Called once at app start. The refresh token is an httpOnly cookie the page cannot
 * see, so the only way to know whether a session exists is to try exchanging it.
 */
export async function bootstrapSession() {
  if (useAuthStore.getState().status !== "loading") return;
  // On failure refreshAccessToken has already cleared the session.
  if (!(await refreshAccessToken())) return;
  try {
    const { data } = await authService.me();
    useAuthStore.getState().confirmUser(data);
  } catch {
    useAuthStore.getState().clearSession();
  }
}

/**
 * After login / register: ask GET /auth/me for the stored active role and the profile summaries
 * BEFORE the session counts as signed in, then sign in and apply them in the same tick. Signing
 * in first would let the sign-in page's guard redirect, and the first pages load, in the default
 * role for a moment. If /auth/me fails the user is signed in with the default role.
 */
export async function startSession(response: AuthResponse) {
  const store = useAuthStore.getState();
  // The token only (status stays as it is), so the /auth/me call is authorised.
  store.setAccessToken(response.tokens.access_token);
  let me: MeResponse | null = null;
  try {
    me = (await authService.me()).data;
  } catch {
    // Signed in all the same; the next /auth/me (e.g. a reload) fills the switcher.
  }
  useAuthStore.getState().signIn(response);
  if (me) useAuthStore.getState().confirmUser(me);
}

/** Drops every cached query except the session's own, so nothing of the previous role shows. */
export function resetRoleQueries() {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "auth" });
}

/**
 * Switch the active role: optimistic in the store (and the X-Active-Role header), cached
 * queries of the old role dropped, then stored on the server. On failure the role goes back
 * and a toast says so. Resolves to whether the switch stuck.
 */
export async function switchActiveRole(role: SelfServiceRole): Promise<boolean> {
  const store = useAuthStore.getState();
  const previous = store.activeRole;
  if (previous === role) return true;
  store.setActiveRole(role);
  resetRoleQueries();
  try {
    const { data } = await authService.setActiveRole(role);
    useAuthStore.getState().confirmUser(data);
    return true;
  } catch {
    if (previous) useAuthStore.getState().setActiveRole(previous);
    resetRoleQueries();
    toast.error(trans("roleSwitcher.failed"));
    return false;
  }
}

/** Asks the server to clear the refresh cookie, then clears the session whatever the outcome. */
export async function signOut() {
  try {
    await authService.logout();
  } catch {
    // Still sign out locally; the cookie expires on its own.
  } finally {
    useAuthStore.getState().clearSession();
    resetRoleQueries();
  }
}
