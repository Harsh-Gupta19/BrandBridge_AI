import { api } from "@/services/apiClient";

import type {
  ApplyContext,
  CampaignResults,
  CollaborationBoard,
  CollaborationDetail,
  CounterIn,
  Invitation,
  InvitationIn,
  InvitePage,
  ProposalCreate,
  ProposalDetail,
  ProposalList,
  RatingIn,
} from "./types";

// Proposals and collaborations. Paths are relative to /api/v1.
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
  /** C01: the ask at my card and the checks before applying. */
  applyContext: (signal: AbortSignal, campaignId: string) =>
    api.get<ApplyContext>(`/creators/me/opportunities/${campaignId}/apply`, { signal }),
  /** C01: a creator's proposal (or a saved draft). */
  pitch: (signal: AbortSignal, campaignId: string, body: ProposalCreate) =>
    api.post<ProposalDetail>(`/campaigns/${campaignId}/proposals`, body, { signal }),
  list: (signal: AbortSignal, box: "incoming" | "outgoing" | "all" = "all", status?: string) =>
    api.get<ProposalList>("/proposals", { signal, params: { box, status } }),
  get: (signal: AbortSignal, id: string) => api.get<ProposalDetail>(`/proposals/${id}`, { signal }),
  counter: (signal: AbortSignal, id: string, body: CounterIn) =>
    api.post<ProposalDetail>(`/proposals/${id}/counter`, body, { signal }),
  accept: (signal: AbortSignal, id: string) =>
    api.post<ProposalDetail>(`/proposals/${id}/accept`, null, { signal }),
  reject: (signal: AbortSignal, id: string) =>
    api.post<ProposalDetail>(`/proposals/${id}/reject`, null, { signal }),
  withdraw: (signal: AbortSignal, id: string) =>
    api.post<ProposalDetail>(`/proposals/${id}/withdraw`, null, { signal }),
  message: (signal: AbortSignal, id: string, body: string) =>
    api.post<ProposalDetail>(`/proposals/${id}/messages`, { body }, { signal }),

  board: (signal: AbortSignal) => api.get<CollaborationBoard>("/collaborations", { signal }),
  /** C06 agreement, C07 workspace, C08 delivered. */
  collaboration: (signal: AbortSignal, id: string) =>
    api.get<CollaborationDetail>(`/collaborations/${id}`, { signal }),
  updateCollaboration: (
    signal: AbortSignal,
    id: string,
    body: { status?: string | null; paid?: boolean | null },
  ) => api.patch<CollaborationDetail>(`/collaborations/${id}`, body, { signal }),
  collaborationMessage: (signal: AbortSignal, id: string, body: string) =>
    api.post<CollaborationDetail>(`/collaborations/${id}/messages`, { body }, { signal }),
  draftAgreement: (signal: AbortSignal, id: string) =>
    api.post<CollaborationDetail>(`/collaborations/${id}/agreement/draft`, null, { signal }),
  approveAgreement: (signal: AbortSignal, id: string) =>
    api.post<CollaborationDetail>(`/collaborations/${id}/agreement/approve`, null, { signal }),
  campaignResults: (signal: AbortSignal, campaignId: string) =>
    api.get<CampaignResults>(`/campaigns/${campaignId}/results`, { signal }),
  rateCollaboration: (signal: AbortSignal, id: string, body: RatingIn) =>
    api.post<CollaborationDetail>(`/collaborations/${id}/rating`, body, { signal }),
};
