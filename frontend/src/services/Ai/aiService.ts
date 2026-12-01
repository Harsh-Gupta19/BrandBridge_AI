import { api } from "@/services/apiClient";

import type { BriefSummary, MatchExplanation, ProposalDraft } from "./types";

// LangChain chain calls used by the screens (behind VITE_AI_CHAINS_ENABLED). Paths are relative
// to /api/v1 and follow the Build Manual's API table. The brief-parse route exists on the API
// for D08 and has no screen yet.
export const aiService = {
  /** E02 "The short answer" (the brand) / B12 "Why this suits you" (the creator), one pair. */
  explanation: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<MatchExplanation>(`/matches/${campaignId}/${creatorId}/explain`, undefined, { signal }),
  /** B12 "The brief in short": plain points about the campaign's brief, for one pair. */
  briefSummary: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<BriefSummary>(`/matches/${campaignId}/${creatorId}/brief-summary`, undefined, { signal }),
  /** E05 "AI-assisted draft" (and Regenerate): an editable message for one stored pair. */
  proposalDraft: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<ProposalDraft>(
      "/ai/proposals/draft",
      { campaign_id: campaignId, creator_id: creatorId },
      { signal },
    ),
};
