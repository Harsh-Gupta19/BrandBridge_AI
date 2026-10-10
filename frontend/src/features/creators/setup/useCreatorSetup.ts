import { useOutletContext } from "react-router-dom";

import { useApi } from "@/hooks/useApi";
import { creatorService } from "@/services/Creators/creatorService";
import type {
  CreatorProfile,
  CreatorProfileWrite,
  CreatorSetupStep,
} from "@/services/Creators/types";

import { nextStep } from "./setupFlow";

/** What CreatorSetupLayout hands every setup screen through the router outlet. */
export interface CreatorSetupContextValue {
  /** `null` until the first account is connected (or the creator starts by hand). */
  profile: CreatorProfile | null;
  /** The screen being shown. */
  step: CreatorSetupStep;
  setProfile: (profile: CreatorProfile) => void;
  /** Re-reads the profile without blanking the page. */
  reload: () => Promise<CreatorProfile | null | undefined>;
  goToStep: (step: CreatorSetupStep) => void;
}

export function useCreatorSetup() {
  return useOutletContext<CreatorSetupContextValue>();
}

interface SaveStepOptions {
  /** Replaces the default "go to the next screen" after a successful save. */
  onSaved?: (profile: CreatorProfile) => void;
}

/**
 * "Save and continue" for a setup screen: POST /creators the first time, PUT
 * /creators/{creatorId} after that, then move to the next screen.
 */
export function useSaveStep({ onSaved }: SaveStepOptions = {}) {
  const { profile, setProfile, step, goToStep } = useCreatorSetup();

  return useApi(
    (signal, body: CreatorProfileWrite) =>
      profile
        ? creatorService.update(signal, profile.id, body)
        : creatorService.create(signal, body),
    {
      onSuccess: (saved) => {
        setProfile(saved);
        if (onSaved) {
          onSaved(saved);
          return;
        }
        const next = nextStep(step, saved);
        if (next) goToStep(next);
      },
    },
  );
}
