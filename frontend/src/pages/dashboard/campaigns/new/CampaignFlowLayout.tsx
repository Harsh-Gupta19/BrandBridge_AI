import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, Outlet, useMatches, useParams, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { MissingBrandSections } from "@/components/setup/MissingBrandSections";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageLoader } from "@/components/PageLoader";
import { Stepper } from "@/components/setup/Stepper";
import {
  CAMPAIGN_STEPS,
  campaignStepConfig,
  isCampaignStepUnlocked,
  pathForCampaignStep,
} from "@/features/campaigns/campaignFlow";
import type { CampaignFlowContextValue } from "@/features/campaigns/useCampaignFlow";
import { isBrandProfileComplete } from "@/features/brands/setup/brandSetupFlow";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import type { BrandProfile } from "@/services/Brands/types";
import { campaignService } from "@/services/Campaigns/campaignService";
import { type Campaign, CampaignStep } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignFlowLayout.module.scss";

export type CampaignRouteHandle = { campaignStep: CampaignStep };

function useCurrentStep(): CampaignStep {
  const matches = useMatches();
  for (let index = matches.length - 1; index >= 0; index -= 1) {
    const handle = matches[index].handle as Partial<CampaignRouteHandle> | undefined;
    if (handle?.campaignStep) return handle.campaignStep;
  }
  return CampaignStep.Describe;
}

// New campaign shell (D07 → D09): loads the brand (its products) and the campaign, shows the
// three-step stepper and the screen. A campaign needs a complete brand profile first.
export function CampaignFlowLayout() {
  const step = useCurrentStep();
  const { id } = useParams();
  const [searchParams] = useSearchParams();
  const { navigateTo } = useAppNavigate();
  const [brand, setBrand] = useState<BrandProfile | null | undefined>(undefined);
  const [campaign, setCampaign] = useState<Campaign | null | undefined>(id ? undefined : null);

  const brandLoad = useApi(brandService.getMine, { immediate: true, onSuccess: setBrand });
  const campaignLoad = useApi((signal, campaignId: string) => campaignService.get(signal, campaignId), {
    onSuccess: setCampaign,
  });
  const loadCampaign = campaignLoad.execute;
  useEffect(() => {
    if (id) void loadCampaign(id);
    else setCampaign(null);
  }, [id, loadCampaign]);

  const goToStep = useCallback(
    (target: CampaignStep, campaignId: string) => {
      const first = searchParams.get("first") ? "?first=1" : "";
      navigateTo(`${pathForCampaignStep(target, campaignId)}${first}`);
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    [navigateTo, searchParams],
  );

  // The brand's first campaign gets a gentler heading.
  const isFirst = Boolean(searchParams.get("first")) || (brand ? brand.campaign_count === 0 : false);

  const context = useMemo<CampaignFlowContextValue | null>(
    () =>
      brand && campaign !== undefined
        ? { brand, campaign, isFirst, step, setCampaign, goToStep }
        : null,
    [brand, campaign, isFirst, step, goToStep],
  );

  const error = brandLoad.error ?? campaignLoad.error;
  if (error) {
    return (
      <ErrorScreen
        error={error}
        onRetry={() => {
          void brandLoad.execute();
          if (id) void loadCampaign(id);
        }}
      />
    );
  }
  if (brand === undefined || campaign === undefined || !context) return <PageLoader />;
  // A campaign needs a brand: send someone without one to brand setup.
  if (brand === null) return <Navigate to={paths.dashboard.brandSetup.accounts} replace />;
  // …and a complete profile: say what is still missing instead of the form.
  if (!isBrandProfileComplete(brand)) {
    return (
      <section className={styles.root}>
        <header className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("campaign.gate.title")}</h1>
          <p className={mergeClassProp(common.pageDescription, styles.description)}>
            {trans("campaign.gate.description")}
          </p>
        </header>
        <Card className={styles.gate}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("campaign.gate.missing")}</CardTitle>
            <CardDescription>{trans("campaign.gate.missingHint")}</CardDescription>
          </CardHeader>
          <CardContent>
            <MissingBrandSections profile={brand} />
          </CardContent>
        </Card>
      </section>
    );
  }
  if (!isCampaignStepUnlocked(step, campaign)) {
    return <Navigate to={pathForCampaignStep(CampaignStep.Describe, campaign?.id)} replace />;
  }

  const { number, titleKey, descriptionKey } = campaignStepConfig(step);

  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <p className={mergeClassProp(common.pageEyebrow, styles.eyebrow)}>
          {isFirst
            ? trans("campaign.eyebrowFirst", { number, total: CAMPAIGN_STEPS.length })
            : trans("campaign.eyebrow", { number, total: CAMPAIGN_STEPS.length })}
        </p>
        <h1 className={common.pageTitle}>{trans(titleKey)}</h1>
        <p className={mergeClassProp(common.pageDescription, styles.description)}>
          {trans(descriptionKey)}
        </p>
      </header>

      <Stepper
        label={trans("campaign.stepperLabel")}
        items={CAMPAIGN_STEPS.map((config) => ({
          key: config.step,
          number: config.number,
          title: trans(
            config.step === CampaignStep.Describe
              ? "campaign.stepper.describe"
              : config.step === CampaignStep.CheckBrief
                ? "campaign.stepper.check"
                : "campaign.stepper.shortlist",
          ),
          done: config.number < campaignStepConfig(step).number ||
            (config.step === CampaignStep.Shortlist && Boolean(campaign?.published_at)),
          current: config.step === step,
          href:
            campaign && isCampaignStepUnlocked(config.step, campaign)
              ? pathForCampaignStep(config.step, campaign.id)
              : undefined,
        }))}
      />

      <Outlet context={context} />
    </section>
  );
}

export { CampaignFlowLayout as Component };
