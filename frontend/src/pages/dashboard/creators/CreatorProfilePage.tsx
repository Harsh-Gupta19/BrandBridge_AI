import { useParams } from "react-router-dom";

import { PagePlaceholder } from "@/components/PagePlaceholder";
import { trans } from "@/i18n";

import styles from "./CreatorProfilePage.module.scss";

export function CreatorProfilePage() {
  const { id } = useParams();

  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.creatorDetail.title", { id: id ?? "" }).trim()}
      description={trans("pages.creatorDetail.description")}
    />
  );
}

export { CreatorProfilePage as Component };
