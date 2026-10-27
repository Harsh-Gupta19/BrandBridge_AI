import { api } from "@/services/apiClient";
import type { Platform } from "@/services/Creators/types";

import type {
  OAuthCompleteRequest,
  OAuthCompleteResponse,
  OAuthReturnToResponse,
  SocialConnection,
  StartConnectionRequest,
} from "./types";

const segment = (platform: Platform) => platform.toLowerCase();

// Social account connect, progress, cancel and disconnect. Paths are relative to /api/v1.
export const integrationService = {
  startConnection: (signal: AbortSignal, platform: Platform, body: StartConnectionRequest) =>
    api.post<SocialConnection>(`/integrations/${segment(platform)}/connections`, body, { signal }),
  getConnection: (signal: AbortSignal, connectionId: string) =>
    api.get<SocialConnection>(`/integrations/connections/${connectionId}`, { signal }),
  cancelConnection: (signal: AbortSignal, connectionId: string) =>
    api.post<SocialConnection>(`/integrations/connections/${connectionId}/cancel`, undefined, {
      signal,
    }),
  /**
   * Finish a sign-in when the platform sends the creator back to the connect dialog. Needs no access token: the
   * single-use state from the platform proves the request.
   */
  oauthReturnTo: (signal: AbortSignal, platform: Platform, state: string) =>
    api.get<OAuthReturnToResponse>(`/integrations/${segment(platform)}/oauth/return-to`, {
      params: { state },
      signal,
    }),
  completeOAuth: (signal: AbortSignal, platform: Platform, body: OAuthCompleteRequest) =>
    api.post<OAuthCompleteResponse>(`/integrations/${segment(platform)}/oauth/complete`, body, {
      signal,
    }),
  /** Removes the connection; numbers already read stay with their dates. */
  disconnect: (signal: AbortSignal, platform: Platform, accountId: string) =>
    api.delete<void>(`/integrations/${segment(platform)}/${accountId}`, { signal }),
};
