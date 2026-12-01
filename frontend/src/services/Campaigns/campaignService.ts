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
  /** D06 row menu / campaign page: a new draft copied from this one, to confirm on D08. */
  duplicate: (signal: AbortSignal, campaignId: string) =>
    api.post<Campaign>(`/campaigns/${campaignId}/duplicate`, undefined, { signal }),
  /** A live campaign stops taking new creators; work under way carries on. */
  close: (signal: AbortSignal, campaignId: string) =>
    api.post<Campaign>(`/campaigns/${campaignId}/close`, undefined, { signal }),
  /** A closed campaign or a draft put away (still under the Closed tab). */
  archive: (signal: AbortSignal, campaignId: string) =>
    api.post<Campaign>(`/campaigns/${campaignId}/archive`, undefined, { signal }),
  /** D08: the shared competitor registry, searched by name or alias. */
  searchCompetitors: (signal: AbortSignal, query: string) =>
    api.get<CompetitorEntry[]>("/competitors", { signal, params: { q: query } }),
};
