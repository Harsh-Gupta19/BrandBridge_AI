import { useNavigation } from "react-router-dom";

import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";

import styles from "./NavigationLoader.module.scss";

// While the next lazy page is downloading, the current page stays on screen.
// This shows a top progress bar + spinner so the click doesn't feel ignored.
export function NavigationLoader() {
  const navigation = useNavigation();
  if (navigation.state === "idle") return null;

  return (
    <>
      <div aria-hidden className={styles.bar} />
      <div className={styles.badge}>
        <Spinner className={styles.spinner} />
        {trans("common.loading")}
      </div>
    </>
  );
}
