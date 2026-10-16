import { api } from "@/services/apiClient";

import type {
  Campaign,
  CampaignStatus,
  CampaignSummary,
  CampaignWrite,
  CompetitorEntry,
} from "./types";

// Campaign calls. Paths are relative to /api/v1.
export const campaignService = {
  /** D06: the signed-in brand's campaigns, newest first. */
  listMine: (signal: AbortSignal, status?: CampaignStatus) =>
    api.get<CampaignSummary[]>("/campaigns", { signal, params: { brand: "me", status } }),
  get: (signal: AbortSignal, campaignId: string) =>
    api.get<Campaign>(`/campaigns/${campaignId}`, { signal }),
  /** D07, first save: creates a DRAFT. */
  create: (signal: AbortSignal, body: CampaignWrite) =>
    api.post<Campaign>("/campaigns", body, { signal }),
  /** Every later save. */
  update: (signal: AbortSignal, campaignId: string, body: CampaignWrite) =>
    api.put<Campaign>(`/campaigns/${campaignId}`, body, { signal }),
  /** D08: the shared competitor registry, searched by name or alias. */
  searchCompetitors: (signal: AbortSignal, query: string) =>
    api.get<CompetitorEntry[]>("/competitors", { signal, params: { q: query } }),
};
