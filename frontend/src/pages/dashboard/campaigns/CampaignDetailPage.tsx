import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";

import { PagePlaceholder } from "@/components/PagePlaceholder";
import { useAuthStore } from "@/features/auth/authStore";
import { AskPanel } from "@/features/knowledge/AskPanel";
import { isRagEnabled } from "@/features/knowledge/flags";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { trans } from "@/i18n";

import styles from "./CampaignDetailPage.module.scss";

export function CampaignDetailPage() {
  const { id } = useParams();
  const activeRole = useAuthStore((state) => state.activeRole);
  const user = useAuthStore((state) => state.user);
  const asCreator = (activeRole ?? user?.roles[0]) === "CREATOR";

  return (
    <div className={styles.root}>
      <PagePlaceholder
        title={trans("pages.campaignDetail.title", { id: id ?? "" }).trim()}
        description={trans("pages.campaignDetail.description")}
      />
      {/* E01 for the campaign's brand (behind VITE_MATCHING_V2_ENABLED). */}
      {isMatchingV2Enabled() && !asCreator && id && (
        <Link className={styles.recommendations} to={paths.dashboard.campaignRecommendations(id)}>
          {trans("matching.terms.seeRecommendations")}
        </Link>
      )}
      {/* Creators ask about this campaign's product (behind VITE_RAG_ENABLED). */}
      {isRagEnabled() && asCreator && id && (
        <AskPanel audience="creator" campaignId={id} className={styles.askPanel} />
      )}
    </div>
  );
}

export { CampaignDetailPage as Component };
