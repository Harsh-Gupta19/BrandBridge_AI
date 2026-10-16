import { trans } from "@/i18n";

import styles from "./RequiredMark.module.scss";

// The "*" after a mandatory field's label. Screen readers hear "required" instead of "star".
export function RequiredMark() {
  return (
    <>
      <span className={styles.mark} aria-hidden>
        *
      </span>
      <span className={styles.srOnly}>{trans("common.required")}</span>
    </>
  );
}
