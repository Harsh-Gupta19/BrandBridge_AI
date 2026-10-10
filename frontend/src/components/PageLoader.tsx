import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./PageLoader.module.scss";

type PageLoaderProps = {
  label?: string;
  fullPage?: boolean;
  className?: string;
};

// Centered spinner for first app load and for sections waiting on data.
export function PageLoader({
  label = trans("common.loading"),
  fullPage,
  className,
}: PageLoaderProps) {
  return (
    <div
      className={mergeClassProp(
        styles.root,
        fullPage ? styles.fullPage : styles.section,
        className,
      )}
    >
      <Spinner className={styles.spinner} />
      <span>{label}</span>
    </div>
  );
}
