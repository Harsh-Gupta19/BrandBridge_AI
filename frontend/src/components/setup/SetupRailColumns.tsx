import type { ReactNode } from "react";

// The creator setup's two-column layout, reused as it is.
import styles from "@/pages/dashboard/creator-setup/SetupColumns.module.scss";

type SetupRailColumnsProps = {
  children: ReactNode;
  /** The completeness card and the screen's help cards. */
  rail: ReactNode;
};

// Brand setup and the new-campaign flow: the form on the left and a sticky rail on the right
// (stacked on small screens). Creator setup has its own SetupColumns, which always shows the
// creator completeness meter; this one takes whatever rail the screen passes.
export function SetupRailColumns({ children, rail }: SetupRailColumnsProps) {
  return (
    <div className={styles.root}>
      <div className={styles.main}>{children}</div>
      <aside className={styles.rail}>{rail}</aside>
    </div>
  );
}
