import type { ReactNode } from "react";

import styles from "./SetupColumns.module.scss";

type SetupColumnsProps = {
  children: ReactNode;
  /** The completeness card and the screen's help cards. */
  rail: ReactNode;
};

// Every setup screen: the form on the left, a sticky rail on the right (stacked on small screens).
export function SetupColumns({ children, rail }: SetupColumnsProps) {
  return (
    <div className={styles.root}>
      <div className={styles.main}>{children}</div>
      <aside className={styles.rail}>{rail}</aside>
    </div>
  );
}
