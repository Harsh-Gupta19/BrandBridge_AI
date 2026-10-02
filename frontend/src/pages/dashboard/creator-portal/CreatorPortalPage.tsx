import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./CreatorPortalPage.module.scss";

export function CreatorPortalPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.creatorPortal.title")}
      description={trans("pages.creatorPortal.description")}
    />
  );
}

export { CreatorPortalPage as Component };
