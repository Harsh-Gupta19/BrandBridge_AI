import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./BrandPortalPage.module.scss";

export function BrandPortalPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.brandPortal.title")}
      description={trans("pages.brandPortal.description")}
    />
  );
}

export { BrandPortalPage as Component };
