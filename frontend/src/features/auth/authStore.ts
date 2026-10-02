import { create } from "zustand";

import type { AuthResponse, AuthUser, UserRole } from "@/types/auth";

const STORAGE_KEY = "brandbridge.session";

type StoredSession = { token: string; user: AuthUser };

type AuthState = {
  token: string | null;
  user: AuthUser | null;
  activeRole: UserRole | null;
  /** `remember` keeps the session in localStorage; otherwise it ends with the tab. */
  signIn: (response: AuthResponse, remember: boolean) => void;
  signOut: () => void;
  setActiveRole: (role: UserRole) => void;
};

function readStoredSession(): StoredSession | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY) ?? sessionStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as StoredSession) : null;
  } catch {
    return null;
  }
}

function writeStoredSession(session: StoredSession | null, remember = false) {
  try {
    localStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(STORAGE_KEY);
    if (session)
      (remember ? localStorage : sessionStorage).setItem(STORAGE_KEY, JSON.stringify(session));
  } catch {
    // Storage can be unavailable (private mode); the in-memory session still works.
  }
}

const stored = readStoredSession();

export const useAuthStore = create<AuthState>((set) => ({
  token: stored?.token ?? null,
  user: stored?.user ?? null,
  activeRole: stored?.user.roles[0] ?? null,
  signIn: ({ access_token, user }, remember) => {
    writeStoredSession({ token: access_token, user }, remember);
    set({ token: access_token, user, activeRole: user.roles[0] ?? null });
  },
  signOut: () => {
    writeStoredSession(null);
    set({ token: null, user: null, activeRole: null });
  },
  setActiveRole: (role) => set({ activeRole: role }),
}));
