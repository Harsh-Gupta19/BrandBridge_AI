import { api } from "@/services/apiClient";

import type { Invitation, InvitationIn, InvitePage } from "./types";

// Proposal calls. Paths are relative to /api/v1.
export const proposalService = {
  /** E05: the shortlist to invite, with card totals, a template message and open proposals. */
  invitePage: (signal: AbortSignal, campaignId: string, creatorIds: string[]) =>
    api.get<InvitePage>(`/campaigns/${campaignId}/invitations/new`, {
      signal,
      params: { creator_id: creatorIds },
      paramsSerializer: { indexes: null },
    }),
  /** E05: invite one creator (a proposal from the brand), or save it as a draft. */
  invite: (signal: AbortSignal, campaignId: string, body: InvitationIn) =>
    api.post<Invitation>(`/campaigns/${campaignId}/invitations`, body, { signal }),
};
