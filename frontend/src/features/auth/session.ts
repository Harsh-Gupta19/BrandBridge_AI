import { authService } from "@/services/Auth/authService";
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

/** Asks the server to clear the refresh cookie, then clears the session whatever the outcome. */
export async function signOut() {
  try {
    await authService.logout();
  } catch {
    // Still sign out locally; the cookie expires on its own.
  } finally {
    useAuthStore.getState().clearSession();
  }
}
