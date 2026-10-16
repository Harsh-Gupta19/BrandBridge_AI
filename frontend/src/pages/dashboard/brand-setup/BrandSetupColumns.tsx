import type { ReactNode } from "react";

import { SetupRailColumns } from "@/components/setup/SetupRailColumns";
import { useBrandSetup } from "@/features/brands/setup/useBrandSetup";

import { BrandCompletenessMeter } from "./BrandCompletenessMeter";

// Brand setup screens: the form, and the brand's completeness above the step's help cards.
export function BrandSetupColumns({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  const { profile } = useBrandSetup();
  return (
    <SetupRailColumns
      rail={
        <>
          <BrandCompletenessMeter profile={profile} />
          {aside}
        </>
      }
    >
      {children}
    </SetupRailColumns>
  );
}
