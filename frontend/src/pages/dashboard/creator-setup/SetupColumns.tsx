import type { ReactNode } from "react";

import { useCreatorSetup } from "@/features/creators/setup/useCreatorSetup";

import { CompletenessMeter } from "./CompletenessMeter";

type SetupColumnsProps = {
  children: ReactNode;
  /** Step-specific cards under the completeness meter. */
  aside?: ReactNode;
};

// Main form on the left, completeness meter and step notes on the right.
export function SetupColumns({ children, aside }: SetupColumnsProps) {
  const { profile } = useCreatorSetup();
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="grid min-w-0 gap-6">{children}</div>
      <aside className="grid gap-4 lg:sticky lg:top-6">
        <CompletenessMeter profile={profile} />
        {aside}
      </aside>
    </div>
  );
}
