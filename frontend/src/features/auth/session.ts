import { isAxiosError } from "axios";

import { authService } from "@/services/Auth/authService";

import { useAuthStore } from "./authStore";

/**
 * Called once at app start. A stored session is a claim, not a fact: the token may
 * have expired while the tab was closed, or the account may have been disabled.
 */
export async function bootstrapSession() {
  if (useAuthStore.getState().status !== "loading") return;
  try {
    const { data } = await authService.me();
    useAuthStore.getState().confirmUser(data);
  } catch (error) {
    const status = isAxiosError(error) ? error.response?.status : undefined;
    if (status === 401 || status === 403) {
      useAuthStore.getState().clearSession();
    } else {
      useAuthStore.getState().clearSession();
    }
  }
}

/** Tells the server, then clears the session whatever the outcome. */
export async function signOut() {
  try {
    await authService.logout();
  } catch {
    // Tokens are stateless server-side; discarding them locally is what signs out.
  } finally {
    useAuthStore.getState().clearSession();
  }
}
