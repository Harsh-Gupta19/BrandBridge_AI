import { useParams } from "react-router-dom";

import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./CampaignDetailPage.module.scss";

export function CampaignDetailPage() {
  const { id } = useParams();

  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.campaignDetail.title", { id: id ?? "" }).trim()}
      description={trans("pages.campaignDetail.description")}
    />
  );
}

export { CampaignDetailPage as Component };
