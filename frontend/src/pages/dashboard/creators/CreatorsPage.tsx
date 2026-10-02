import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./CreatorsPage.module.scss";

export function CreatorsPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.creators.title")}
      description={trans("pages.creators.description")}
    />
  );
}

export { CreatorsPage as Component };
