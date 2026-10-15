import { useOutletContext } from "react-router-dom";

import { useApi } from "@/hooks/useApi";
import type { BrandProfile } from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import type { Campaign, CampaignStep, CampaignWrite } from "@/services/Campaigns/types";

/** What CampaignFlowLayout hands D07–D09 through the router outlet. */
export interface CampaignFlowContextValue {
  /** `null` on a brand-new campaign (D07 before its first save). */
  campaign: Campaign | null;
  brand: BrandProfile;
  /** The brand's first campaign, part of brand setup. */
  isFirst: boolean;
  step: CampaignStep;
  setCampaign: (campaign: Campaign) => void;
  goToStep: (step: CampaignStep, campaignId: string) => void;
}

export function useCampaignFlow() {
  return useOutletContext<CampaignFlowContextValue>();
}

/** POST /campaigns the first time, PUT /campaigns/{id} after that. */
export function useSaveCampaign(onSaved?: (campaign: Campaign) => void) {
  const { campaign, setCampaign } = useCampaignFlow();
  return useApi(
    (signal, body: CampaignWrite) =>
      campaign
        ? campaignService.update(signal, campaign.id, body)
        : campaignService.create(signal, body),
    {
      onSuccess: (saved) => {
        setCampaign(saved);
        onSaved?.(saved);
      },
    },
  );
}
