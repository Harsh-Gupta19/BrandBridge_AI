import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandLogo.module.scss";

type BrandLogoProps = {
  className?: string;
};

export function BrandLogo({ className }: BrandLogoProps) {
  return (
    <span className={mergeClassProp(styles.root, className)}>
      <span aria-hidden className={styles.mark}>
        <span className={styles.markDot} />
      </span>
      <span className={styles.name}>
        {trans("common.appName")}
      </span>
    </span>
  );
}
