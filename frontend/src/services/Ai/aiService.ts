import { api } from "@/services/apiClient";

import type { MatchExplanation, ProposalDraft } from "./types";

// LangChain chain calls used by the screens (behind VITE_AI_CHAINS_ENABLED). Paths are relative
// to /api/v1 and follow the Build Manual's API table. The brief-parse route exists on the API
// for D08 and has no screen yet.
export const aiService = {
  /** E02 "In a sentence" for one stored pair (the campaign's brand). */
  explanation: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<MatchExplanation>(`/matches/${campaignId}/${creatorId}/explain`, undefined, { signal }),
  /** E05 "AI-assisted draft" (and Regenerate): an editable message for one stored pair. */
  proposalDraft: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<ProposalDraft>(
      "/ai/proposals/draft",
      { campaign_id: campaignId, creator_id: creatorId },
      { signal },
    ),
};
