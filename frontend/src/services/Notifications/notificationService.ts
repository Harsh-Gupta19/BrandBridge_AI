import { api } from "@/services/apiClient";

import type { Notifications } from "./types";

// A06 Notifications. Paths are relative to /api/v1; the active role travels in X-Active-Role.
export const notificationService = {
  /** The derived inbox for the active role, newest first. Read-only. */
  list: (signal: AbortSignal) => api.get<Notifications>("/notifications", { signal }),
};
