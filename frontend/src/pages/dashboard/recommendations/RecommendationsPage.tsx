import { Plus, Users } from "lucide-react";
import { Link, Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { MenuLanding } from "@/components/MenuLanding";
import { PageLoader } from "@/components/PageLoader";
import { buttonVariants } from "@/components/ui/button";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";

// "Discover" in the brand menu. The ranked list (E01) belongs to one campaign, so this opens the
// list of the most recently updated live campaign, or says how to get one.
export function RecommendationsPage() {
  const campaigns = useApi((signal) => campaignService.listMine(signal), { immediate: true });

  if (campaigns.error) {
    return <ErrorScreen error={campaigns.error} onRetry={() => void campaigns.execute()} />;
  }
  if (!campaigns.data) return <PageLoader />;

  const live = campaigns.data
    .filter((campaign) => campaign.status === CampaignStatus.Published)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];
  if (live) return <Navigate to={paths.dashboard.campaignRecommendations(live.id)} replace />;

  return (
    <MenuLanding
      title={trans("discoverLanding.title")}
      description={trans("discoverLanding.description")}
      icon={Users}
      emptyTitle={trans("discoverLanding.emptyTitle")}
      emptyText={trans("discoverLanding.emptyText")}
    >
      <Link to={paths.dashboard.newCampaign.root} className={buttonVariants()}>
        <Plus data-icon="inline-start" />
        {trans("discoverLanding.newCampaign")}
      </Link>
      <Link to={paths.dashboard.campaigns} className={buttonVariants({ variant: "outline" })}>
        {trans("discoverLanding.allCampaigns")}
      </Link>
    </MenuLanding>
  );
}

export { RecommendationsPage as Component };
