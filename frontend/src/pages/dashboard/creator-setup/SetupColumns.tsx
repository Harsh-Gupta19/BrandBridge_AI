import type { ReactNode } from "react";

import { SetupColumns as Columns } from "@/components/setup/SetupColumns";
import { useCreatorSetup } from "@/features/creators/setup/useCreatorSetup";

import { CompletenessMeter } from "./CompletenessMeter";

type SetupColumnsProps = {
  children: ReactNode;
  /** Step-specific cards under the completeness meter. */
  aside?: ReactNode;
};

// Creator setup screens: the form, and the profile's completeness above the step's help cards.
export function SetupColumns({ children, aside }: SetupColumnsProps) {
  const { profile } = useCreatorSetup();
  return (
    <Columns
      rail={
        <>
          <CompletenessMeter profile={profile} />
          {aside}
        </>
      }
    >
      {children}
    </Columns>
  );
}
