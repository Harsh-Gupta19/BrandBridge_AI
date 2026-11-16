import { api } from "@/services/apiClient";

import type {
  ApplyContext,
  CampaignResults,
  CollaborationBoard,
  CollaborationDetail,
  CounterIn,
  RatingIn,
  InvitationsFromDrafts,
  ProposalCreate,
  ProposalDetail,
  ProposalList,
} from "./types";

// Proposals and collaborations. Paths are relative to /api/v1.
export const proposalService = {
  /** Brand invites one creator to a published campaign (from E02 or E01). */
  invite: (
    signal: AbortSignal,
    campaignId: string,
    body: ProposalCreate & { creator_id: string },
  ) => api.post<ProposalDetail>(`/campaigns/${campaignId}/invitations`, body, { signal }),
  /** Brand sends the approved E05 drafts as invitations, one per creator. */
  inviteFromDrafts: (signal: AbortSignal, campaignId: string) =>
    api.post<InvitationsFromDrafts>(`/campaigns/${campaignId}/invitations/from-drafts`, null, {
      signal,
    }),
  /** Creator pitches a published campaign (from B12). */
  /** C01: the ask at my card and the checks before applying. */
  applyContext: (signal: AbortSignal, campaignId: string) =>
    api.get<ApplyContext>(`/creators/me/opportunities/${campaignId}/apply`, { signal }),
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
