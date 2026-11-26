import { api } from "@/services/apiClient";

import type { MatchExplanation } from "./types";

// LangChain chain calls used by the screens (behind VITE_AI_CHAINS_ENABLED). Paths are relative
// to /api/v1 and follow the Build Manual's API table. The proposal-draft and brief-parse routes
// exist on the API for E05 / C01 / D08 and have no screen yet.
export const aiService = {
  /** E02 "In a sentence" for one stored pair (the campaign's brand). */
  explanation: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.post<MatchExplanation>(`/matches/${campaignId}/${creatorId}/explain`, undefined, { signal }),
};
