import { useParams } from "react-router-dom";

import { PagePlaceholder } from "@/components/PagePlaceholder";
import { useAuthStore } from "@/features/auth/authStore";
import { AskPanel } from "@/features/knowledge/AskPanel";
import { isRagEnabled } from "@/features/knowledge/flags";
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
      {/* Creators ask about this campaign's product (behind VITE_RAG_ENABLED). */}
      {isRagEnabled() && asCreator && id && (
        <AskPanel audience="creator" campaignId={id} className={styles.askPanel} />
      )}
    </div>
  );
}

export { CampaignDetailPage as Component };
