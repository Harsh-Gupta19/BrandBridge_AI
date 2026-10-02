import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./ProposalsPage.module.scss";

export function ProposalsPage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.proposals.title")}
      description={trans("pages.proposals.description")}
    />
  );
}

export { ProposalsPage as Component };
