import type { ReactNode } from "react";

import { SetupColumns } from "@/components/setup/SetupColumns";
import { useBrandSetup } from "@/features/brands/setup/useBrandSetup";

import { BrandCompletenessMeter } from "./BrandCompletenessMeter";

// Brand setup screens: the form, and the brand's completeness above the step's help cards.
export function BrandSetupColumns({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  const { profile } = useBrandSetup();
  return (
    <SetupColumns
      rail={
        <>
          <BrandCompletenessMeter profile={profile} />
          {aside}
        </>
      }
    >
      {children}
    </SetupColumns>
  );
}
