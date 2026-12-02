import { api } from "@/services/apiClient";

// B15a (backend/app/schemas/knowledge_campaigns.py): the campaigns a creator can ask about.
// Kept apart from knowledgeService.ts (the ask path, owned by the knowledge workstream).

/** "open": not linked to the creator, but a published campaign whose product sheet they may ask
 * about before applying. */
export type CampaignLink = "proposal" | "invitation" | "collaboration" | "match" | "review" | "open";

/** One document a creator's questions about the campaign search (B15 "What's searchable here"). */
export interface CampaignDocument {
  id: string;
  title: string;
  filename: string;
  document_type: string;
  product_name: string | null;
  page_count: number | null;
  sections: number;
  status: "ready" | "reading" | "failed";
  /** AI_SAMPLE_GUIDELINE: a sample guideline written by BrandBridge AI, not issued by the brand. */
  source_kind?: "DOCUMENT" | "AI_SAMPLE_GUIDELINE";
}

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
  /** Only from `get` (B15); the list leaves it empty. */
  shared_documents?: CampaignDocument[];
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
