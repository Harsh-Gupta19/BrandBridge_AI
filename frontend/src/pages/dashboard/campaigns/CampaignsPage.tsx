import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./CampaignsPage.module.scss";

export function CampaignsPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.campaigns.title")}
      description={trans("pages.campaigns.description")}
    />
  );
}

export { CampaignsPage as Component };
