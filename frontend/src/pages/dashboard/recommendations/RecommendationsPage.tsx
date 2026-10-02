import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./RecommendationsPage.module.scss";

export function RecommendationsPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.recommendations.title")}
      description={trans("pages.recommendations.description")}
    />
  );
}

export { RecommendationsPage as Component };
