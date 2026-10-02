import type { AuthUser } from "@/services/Auth/types";

// The only module that touches web storage for auth. Moving tokens to an httpOnly
// cookie later means changing this file only.

const STORAGE_KEY = "brandbridge.session";

export type StoredSession = {
  user: AuthUser;
  accessToken: string;
  refreshToken: string;
};

function storages(): Storage[] {
  try {
    return [localStorage, sessionStorage];
  } catch {
    return []; // storage blocked (private mode, sandbox): the session lives in memory only
  }
}

export const authStorage = {
  read(): StoredSession | null {
    for (const storage of storages()) {
      try {
        const raw = storage.getItem(STORAGE_KEY);
        if (raw) {
          const value = JSON.parse(raw) as StoredSession;
          if (
            typeof value?.accessToken === "string" &&
            typeof value?.refreshToken === "string" &&
            typeof value?.user?.id === "string" &&
            Array.isArray(value.user.roles) &&
            value.user.roles.every((role) => ["CREATOR", "BRAND", "ADMIN"].includes(role))
          )
            return value;
          storage.removeItem(STORAGE_KEY);
        }
      } catch {
        // unreadable entry: treat as signed out
      }
    }
    return null;
  },

  /** `remember` = survive closing the browser. Omit it to keep the current choice. */
  write(session: StoredSession, remember?: boolean) {
    const [local, perTab] = storages();
    if (!local || !perTab) return;
    try {
      const keep = remember ?? local.getItem(STORAGE_KEY) !== null;
      this.clear();
      (keep ? local : perTab).setItem(STORAGE_KEY, JSON.stringify(session));
    } catch {
      // quota or blocked storage: the in-memory session still works for this tab
    }
  },

  clear() {
    for (const storage of storages()) {
      try {
        storage.removeItem(STORAGE_KEY);
      } catch {
        // nothing to clear
      }
    }
  },
};
