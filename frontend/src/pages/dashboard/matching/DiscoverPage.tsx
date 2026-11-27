import { ArrowRight } from "lucide-react";
import { Link, Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { campaignWindow, LIVE_STATUSES } from "@/features/campaigns/campaignDisplay";
import { InitialsAvatar } from "@/features/matching/MatchParts";
import { toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import common from "@/common.module.scss";

import styles from "./DiscoverPage.module.scss";

/** The brand's Discover tab: its live campaigns, each opening on its ranked creators (E01). With
 * a single live campaign it goes straight to that list. */
export function DiscoverPage() {
  const campaigns = useApi(campaignService.listMine, { immediate: true });

  if (campaigns.error) return <ErrorScreen error={campaigns.error} onRetry={() => void campaigns.execute()} />;
  if (!campaigns.data) return <PageLoader />;
  const live = campaigns.data.filter((c) => LIVE_STATUSES.includes(c.status));
  if (live.length === 1) return <Navigate to={paths.dashboard.campaignRecommendations(live[0].id)} replace />;

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("matching.discover.discoverTitle")}</h1>
        <p className={common.pageDescription}>
          {live.length ? trans("matching.discover.pickCampaign") : trans("matching.discover.noLive")}
        </p>
      </header>
      <div className={styles.grid}>
        {live.map((campaign) => (
          <Card key={campaign.id}>
            <CardContent className={styles.card}>
              <InitialsAvatar name={campaign.title} tone={toneOf(campaign.id)} square />
              <div className={styles.text}>
                <p className={styles.title}>{campaign.title}</p>
                <p className={common.hint}>
                  {[campaign.product_name, campaignWindow(campaign)].filter(Boolean).join(" · ")}
                </p>
                <p className={common.hint}>{trans("matching.discover.matchedCount", { count: campaign.matched })}</p>
                <Link to={paths.dashboard.campaignExclusions(campaign.id)} className={common.link}>
                  {trans("matching.exclusions.title")}
                </Link>
              </div>
              <Link
                to={paths.dashboard.campaignRecommendations(campaign.id)}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                {trans("matching.discover.openList")}
                <ArrowRight aria-hidden />
              </Link>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

export { DiscoverPage as Component };
