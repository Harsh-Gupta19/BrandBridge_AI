import { api } from "@/services/apiClient";
import type { Platform } from "@/services/Creators/types";

import type { SocialConnection, StartConnectionRequest, SyncResponse } from "./types";

const segment = (platform: Platform) => platform.toLowerCase();

// Social account connect, sync and disconnect. Paths are relative to /api/v1.
export const integrationService = {
  startConnection: (signal: AbortSignal, platform: Platform, body: StartConnectionRequest) =>
    api.post<SocialConnection>(`/integrations/${segment(platform)}/connections`, body, { signal }),
  getConnection: (signal: AbortSignal, connectionId: string) =>
    api.get<SocialConnection>(`/integrations/connections/${connectionId}`, { signal }),
  sync: (signal: AbortSignal, platform: Platform, accountId: string) =>
    api.post<SyncResponse>(`/integrations/${segment(platform)}/${accountId}/sync`, undefined, {
      signal,
    }),
  /** Removes the connection; numbers already read stay with their dates. */
  disconnect: (signal: AbortSignal, platform: Platform, accountId: string) =>
    api.delete<void>(`/integrations/${segment(platform)}/${accountId}`, { signal }),
};
