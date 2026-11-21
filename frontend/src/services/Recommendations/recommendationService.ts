import { api } from "@/services/apiClient";

import type {
  BrandView,
  LeftOut,
  Exclusions,
  Explanation,
  InviteDrafts,
  KnowledgeAnswer,
  Opportunities,
  Recommendations,
  WorkflowRun,
} from "./types";

// Discovery calls. Paths are relative to /api/v1.
export const recommendationService = {
  /** E01: the stored ranking for a campaign (built from match_scores). */
  get: (signal: AbortSignal, campaignId: string, topK = 10) =>
    api.get<Recommendations>(`/campaigns/${campaignId}/recommendations`, {
      signal,
      params: { top_k: topK },
    }),
  /** Run the pipeline (eligibility, retrieval, features, scores, re-rank, persist). */
  generate: (signal: AbortSignal, campaignId: string, topK = 10) =>
    api.post<Recommendations>(`/campaigns/${campaignId}/recommendations/generate`, null, {
      signal,
      params: { top_k: topK },
    }),
  /** E03: who the rules left out, and why. */
  exclusions: (signal: AbortSignal, campaignId: string) =>
    api.get<Exclusions>(`/campaigns/${campaignId}/exclusions`, { signal }),
  /**
   * B11: the signed-in creator's opportunity feed (computed on first open). Its own path:
   * `/creators/me/opportunities` is the search module's suggestions list, a different shape.
   */
  opportunities: (signal: AbortSignal, topK = 10) =>
    api.get<Opportunities>("/creators/me/opportunity-feed", { signal, params: { top_k: topK } }),
  /** F9: the grounded explanation for one pair, brand side (E02). */
  brandExplanation: (signal: AbortSignal, campaignId: string, creatorId: string, force = false) =>
    api.get<Explanation>(`/campaigns/${campaignId}/recommendations/${creatorId}/explanation`, {
      signal,
      params: { force },
    }),
  /** F9: the grounded explanation for one feed item, creator side (B12). */
  creatorExplanation: (signal: AbortSignal, campaignId: string, force = false) =>
    api.get<Explanation>(`/creators/me/opportunities/${campaignId}/explanation`, {
      signal,
      params: { force },
    }),
  /** F11: ask a question over a brand's documents (B15: the brand behind a feed campaign). */
  askKnowledge: (
    signal: AbortSignal,
    body: { owner_id: string; question: string; campaign_id?: string },
  ) => api.post<KnowledgeAnswer>("/knowledge/query", { owner_type: "BRAND", ...body }, { signal }),
  /** F12: the LangGraph match workflow, run to the human-approval interrupt. */
  startWorkflow: (signal: AbortSignal, campaignId: string) =>
    api.post<WorkflowRun>(`/campaigns/${campaignId}/workflow/start`, null, { signal }),
  decideWorkflow: (
    signal: AbortSignal,
    runId: string,
    body: { approved: boolean; creator_ids: string[]; note?: string },
  ) => api.post<WorkflowRun>(`/ai/runs/${runId}/decide`, body, { signal }),
  /** E05: card totals and a draft message for the chosen creators. */
  inviteDrafts: (signal: AbortSignal, campaignId: string, creatorIds: string[]) =>
    api.get<InviteDrafts>(`/campaigns/${campaignId}/invite-drafts`, {
      signal,
      params: { creators: creatorIds.join(",") },
    }),
  /** B11: why the other published campaigns didn't reach me, counted by rule. */
  leftOut: (signal: AbortSignal) =>
    api.get<LeftOut>("/creators/me/opportunities-left-out", { signal }),
  /** B16 / B15: the brand behind one campaign, as I see it, with the documents I could ask. */
  brandView: (signal: AbortSignal, campaignId: string) =>
    api.get<BrandView>(`/creators/me/opportunities/${campaignId}/brand`, { signal }),
  refreshOpportunities: (signal: AbortSignal, topK = 10) =>
    api.post<Opportunities>("/creators/me/opportunities/refresh", null, {
      signal,
      params: { top_k: topK },
    }),
};
