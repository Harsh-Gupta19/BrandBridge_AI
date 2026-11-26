import { api } from "@/services/apiClient";

import type { CampaignMatchRun } from "./types";

// LangGraph campaign-match flow (behind VITE_AI_WORKFLOW_ENABLED), used by E05. Paths relative
// to /api/v1.
export const workflowService = {
  /** Run the graph on E05's shortlist up to the human-approval interrupt. */
  start: (signal: AbortSignal, campaignId: string, creatorIds: string[]) =>
    api.post<CampaignMatchRun>(
      "/ai/campaign-match",
      { campaign_id: campaignId, creator_ids: creatorIds },
      { signal },
    ),
  /** The brand's approval resumes the run: one DRAFT invitation per creator. Nothing is sent. */
  approve: (signal: AbortSignal, runId: string, creatorIds: string[]) =>
    api.post<CampaignMatchRun>(
      `/ai/campaign-match/${runId}/approve`,
      { creator_ids: creatorIds },
      { signal },
    ),
};
