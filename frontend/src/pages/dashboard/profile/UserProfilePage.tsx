import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./UserProfilePage.module.scss";

export function UserProfilePage() {
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.profile.title")}
      description={trans("pages.profile.description")}
    />
  );
}

export { UserProfilePage as Component };
