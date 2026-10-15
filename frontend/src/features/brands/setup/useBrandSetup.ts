import { useOutletContext } from "react-router-dom";

import { useApi } from "@/hooks/useApi";
import { brandService } from "@/services/Brands/brandService";
import type { BrandProfile, BrandProfileWrite, BrandSetupStep } from "@/services/Brands/types";

import { nextBrandStep } from "./brandSetupFlow";

/** What BrandSetupLayout hands every brand setup screen through the router outlet. */
export interface BrandSetupContextValue {
  /** `null` until the first account is connected or the brand skips connecting. */
  profile: BrandProfile | null;
  step: BrandSetupStep;
  setProfile: (profile: BrandProfile) => void;
  reload: () => Promise<BrandProfile | null | undefined>;
  goToStep: (step: BrandSetupStep) => void;
}

export function useBrandSetup() {
  return useOutletContext<BrandSetupContextValue>();
}

/** POST /brands the first time, PUT /brands/{id} after that. */
export function saveBrand(signal: AbortSignal, profile: BrandProfile | null, body: BrandProfileWrite) {
  return profile ? brandService.update(signal, profile.id, body) : brandService.create(signal, body);
}

interface SaveStepOptions {
  /** Replaces the default "go to the next screen" after a successful save. */
  onSaved?: (profile: BrandProfile) => void;
}

/** "Save and continue" for a brand setup screen: save its sections, then move on. */
export function useSaveBrandStep({ onSaved }: SaveStepOptions = {}) {
  const { profile, setProfile, step, goToStep } = useBrandSetup();

  return useApi((signal, body: BrandProfileWrite) => saveBrand(signal, profile, body), {
    onSuccess: (saved) => {
      setProfile(saved);
      if (onSaved) {
        onSaved(saved);
        return;
      }
      const next = nextBrandStep(step, saved);
      if (next) goToStep(next);
    },
  });
}
