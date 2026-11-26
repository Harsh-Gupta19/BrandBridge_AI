import { api } from "@/services/apiClient";

import type { BriefDraft, MatchExplanation, ProposalDraft } from "./types";

// LangChain chain calls (behind VITE_AI_CHAINS_ENABLED). Paths are relative to /api/v1 and follow
// the Build Manual's API table.
export const aiService = {
  /** "Why this match?" for one stored pair (brand or creator; the API shapes it). */
  explanation: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<MatchExplanation>(`/matches/${campaignId}/${creatorId}/explain`, undefined, { signal }),
  /** An editable draft from the caller's side of the match. Nothing is saved or sent. */
  proposalDraft: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<ProposalDraft>(
      "/ai/proposals/draft",
      { campaign_id: campaignId, creator_id: creatorId },
      { signal },
    ),
  /** D08: the stored brief read into suggestions with a confidence each. Writes no requirement. */
  parseBrief: (signal: AbortSignal, campaignId: string) =>
    api.post<BriefDraft>(`/campaigns/${campaignId}/parse-brief`, undefined, { signal }),
};
