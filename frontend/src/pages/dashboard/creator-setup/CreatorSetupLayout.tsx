import { useCallback, useMemo, useState } from "react";
import { Navigate, Outlet, useMatches } from "react-router-dom";

import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import {
  pathForStep,
  sectionConfig,
  SETUP_SECTIONS,
  stepConfig,
} from "@/features/creators/setup/setupFlow";
import type { CreatorSetupContextValue } from "@/features/creators/setup/useCreatorSetup";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { creatorService } from "@/services/Creators/creatorService";
import { type CreatorProfile, CreatorSetupStep } from "@/services/Creators/types";

import { SetupStepper } from "./SetupStepper";
import { StepParts } from "./StepParts";

import styles from "./CreatorSetupLayout.module.scss";

export type SetupRouteHandle = { setupStep: CreatorSetupStep };

function useCurrentStep(): CreatorSetupStep {
  const matches = useMatches();
  for (let index = matches.length - 1; index >= 0; index -= 1) {
    const handle = matches[index].handle as Partial<SetupRouteHandle> | undefined;
    if (handle?.setupStep) return handle.setupStep;
  }
  return CreatorSetupStep.ConnectAccounts;
}

// Creator setup shell (B01–B09): loads the profile once, shows the header, the four-step
// stepper and the part indicator, and hands the profile to the screen below.
export function CreatorSetupLayout() {
  const step = useCurrentStep();
  const { navigateTo } = useAppNavigate();
  // `undefined` while the first load is in flight; `null` when the creator hasn't started.
  const [profile, setProfile] = useState<CreatorProfile | null | undefined>(undefined);

  const load = useApi(creatorService.getMine, {
    immediate: true,
    onSuccess: (data) => setProfile(data),
  });
  const { execute } = load;

  const reload = useCallback(() => execute(), [execute]);
  const goToStep = useCallback(
    (target: CreatorSetupStep) => {
      navigateTo(pathForStep(target));
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    [navigateTo],
  );

  const context = useMemo<CreatorSetupContextValue>(
    () => ({
      profile: profile ?? null,
      step,
      setProfile: (next) => setProfile(next),
      reload,
      goToStep,
    }),
    [profile, step, reload, goToStep],
  );

  if (profile === undefined) {
    if (load.error) return <ErrorScreen error={load.error} onRetry={() => void reload()} />;
    return <PageLoader />;
  }

  // Nothing exists yet: every screen but "Connect accounts" needs a profile.
  if (profile === null && step !== CreatorSetupStep.ConnectAccounts) {
    return <Navigate to={pathForStep(CreatorSetupStep.ConnectAccounts)} replace />;
  }

  const { section, titleKey, descriptionKey } = stepConfig(step);
  const { number, parts } = sectionConfig(section);

  return (
    <section className={cn(styles.root, "grid gap-6")}>
      <header className="grid gap-1">
        <p className="text-xs font-semibold tracking-wider text-success uppercase">
          {trans("creatorSetup.eyebrow", { number, total: SETUP_SECTIONS.length })}
        </p>
        <h1 className="font-heading text-3xl font-bold tracking-tight">{trans(titleKey)}</h1>
        <p className="max-w-3xl text-muted-foreground">{trans(descriptionKey)}</p>
      </header>

      <SetupStepper profile={profile} currentSection={section} />
      {parts.length ? <StepParts parts={parts} step={step} profile={profile} /> : null}

      <Outlet context={context} />
    </section>
  );
}

export { CreatorSetupLayout as Component };
