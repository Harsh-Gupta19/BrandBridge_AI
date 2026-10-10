import type { ReactNode } from "react";

import { useCreatorSetup } from "@/features/creators/setup/useCreatorSetup";

import { CompletenessMeter } from "./CompletenessMeter";

import styles from "./SetupColumns.module.scss";

type SetupColumnsProps = {
  children: ReactNode;
  /** Step-specific cards under the completeness meter. */
  aside?: ReactNode;
};

// Main form on the left, completeness meter and step notes on the right.
export function SetupColumns({ children, aside }: SetupColumnsProps) {
  const { profile } = useCreatorSetup();
  return (
    <div className={styles.root}>
      <div className={styles.main}>{children}</div>
      <aside className={styles.rail}>
        <CompletenessMeter profile={profile} />
        {aside}
      </aside>
    </div>
  );
}
