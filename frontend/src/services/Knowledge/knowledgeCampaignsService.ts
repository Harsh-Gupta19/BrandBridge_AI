import { api } from "@/services/apiClient";

// B15a (backend/app/schemas/knowledge_campaigns.py): the campaigns a creator can ask about.
// Kept apart from knowledgeService.ts (the ask path, owned by the knowledge workstream).

export type CampaignLink = "proposal" | "invitation" | "collaboration" | "match" | "review";

export interface KnowledgeCampaign {
  campaign_id: string;
  campaign_name: string;
  brand_id: string;
  brand_name: string;
  link: CampaignLink;
  /** False for "review": asking opens once the creator is matched (decision D2). */
  askable: boolean;
  match_pct: number | null;
  /** Documents shared with creators: ready, reading (pending + processing), failed. */
  documents: { ready: number; reading: number; failed: number };
}

export interface KnowledgeCampaignsPage {
  items: KnowledgeCampaign[];
  total: number;
}

export const knowledgeCampaignsService = {
  list: (signal: AbortSignal, brandId?: string) =>
    api.get<KnowledgeCampaignsPage>("/knowledge/campaigns", {
      signal,
      params: { brand_id: brandId, limit: 100 },
    }),
  /** One linked campaign; 404 when the creator isn't linked to it. */
  get: (signal: AbortSignal, campaignId: string) =>
    api.get<KnowledgeCampaign>(`/knowledge/campaigns/${campaignId}`, { signal }),
};
