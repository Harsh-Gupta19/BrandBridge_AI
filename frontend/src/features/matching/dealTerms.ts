import type { Campaign, DeliverableCount } from "@/services/Campaigns/types";

/** The deal types a campaign can offer: the creators' own vocabulary (no BARTER_PLUS_FEE). */
export const COLLABORATION_MODELS = ["PAID", "AFFILIATE", "BARTER", "GIFTING"] as const;
export type CollaborationModel = (typeof COLLABORATION_MODELS)[number];

export interface DealTerms {
  collaboration_model: CollaborationModel | "";
  deliverables: DeliverableCount[];
  strict_budget: boolean;
}

export function dealTermsFrom(campaign: Campaign): DealTerms {
  const r = campaign.requirements;
  const model = (r.collaboration_model ?? "") as CollaborationModel | "";
  return {
    collaboration_model: COLLABORATION_MODELS.includes(model as CollaborationModel) ? model : "",
    deliverables: r.deliverables ?? [],
    strict_budget: r.strict_budget ?? false,
  };
}
