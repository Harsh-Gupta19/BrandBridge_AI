import { useCallback, useMemo, useState } from "react";
import { Navigate, Outlet, useMatches } from "react-router-dom";

import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Stepper } from "@/components/setup/Stepper";
import {
  BRAND_SECTIONS,
  brandSectionConfig,
  brandStepConfig,
  brandStepperItems,
  isBrandStepUnlocked,
  pathForBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import type { BrandSetupContextValue } from "@/features/brands/setup/useBrandSetup";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { type BrandProfile, BrandSetupStep } from "@/services/Brands/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./BrandSetupLayout.module.scss";

export type BrandSetupRouteHandle = { brandSetupStep: BrandSetupStep };

function useCurrentStep(): BrandSetupStep {
  const matches = useMatches();
  for (let index = matches.length - 1; index >= 0; index -= 1) {
    const handle = matches[index].handle as Partial<BrandSetupRouteHandle> | undefined;
    if (handle?.brandSetupStep) return handle.brandSetupStep;
  }
  return BrandSetupStep.ConnectAccounts;
}

// Brand setup shell (D01–D04): loads the brand profile once, shows the header and the four-step
// stepper, and hands the profile to the screen below.
export function BrandSetupLayout() {
  const step = useCurrentStep();
  const { navigateTo } = useAppNavigate();
  // `undefined` while loading; `null` when the brand hasn't started.
  const [profile, setProfile] = useState<BrandProfile | null | undefined>(undefined);

  const load = useApi(brandService.getMine, {
    immediate: true,
    onSuccess: (data) => setProfile(data),
  });
  const { execute } = load;
  const reload = useCallback(() => execute(), [execute]);
  const goToStep = useCallback(
    (target: BrandSetupStep) => {
      navigateTo(pathForBrandStep(target));
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    [navigateTo],
  );

  const context = useMemo<BrandSetupContextValue>(
    () => ({ profile: profile ?? null, step, setProfile, reload, goToStep }),
    [profile, step, reload, goToStep],
  );

  if (profile === undefined) {
    if (load.error) return <ErrorScreen error={load.error} onRetry={() => void reload()} />;
    return <PageLoader />;
  }

  if (!isBrandStepUnlocked(step, profile)) {
    return <Navigate to={pathForBrandStep(BrandSetupStep.ConnectAccounts)} replace />;
  }

  const { section, titleKey, descriptionKey } = brandStepConfig(step);
  const { number } = brandSectionConfig(section);
  // "Profile complete" is past the last section: no step is current.
  const done = step === BrandSetupStep.Complete;

  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <p className={mergeClassProp(common.pageEyebrow, styles.eyebrow)}>
          {done
            ? trans("brandSetup.eyebrowDone")
            : trans("brandSetup.eyebrow", { number, total: BRAND_SECTIONS.length })}
        </p>
        <h1 className={common.pageTitle}>{trans(titleKey)}</h1>
        <p className={mergeClassProp(common.pageDescription, styles.description)}>
          {trans(descriptionKey)}
        </p>
      </header>

      <Stepper label={trans("creatorSetup.stepperLabel")} items={brandStepperItems(profile, done ? null : section)} />

      <Outlet context={context} />
    </section>
  );
}

export { BrandSetupLayout as Component };
