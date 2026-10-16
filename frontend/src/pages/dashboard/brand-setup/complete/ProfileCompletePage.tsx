import { ArrowRight, CircleAlert, CircleCheck, Megaphone, Rocket } from "lucide-react";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { MissingBrandSections } from "@/components/setup/MissingBrandSections";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import {
  brandCompletenessScore,
  canPublishBrand,
  isBrandProfileComplete,
} from "@/features/brands/setup/brandSetupFlow";
import { saveBrand, useBrandSetup } from "@/features/brands/setup/useBrandSetup";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { BrandProfileStatus, BrandSetupStep } from "@/services/Brands/types";
import common from "@/common.module.scss";

import { BrandSetupColumns } from "../BrandSetupColumns";

import styles from "./ProfileCompletePage.module.scss";

// End of brand setup: says the profile is complete (or what is still missing), offers publishing,
// and only then leads on to creating a campaign. Campaigns are not part of the profile.
export function ProfileCompletePage() {
  const { profile, setProfile, goToStep } = useBrandSetup();
  const { navigateTo } = useAppNavigate();
  const publish = useApi(
    (signal) =>
      saveBrand(signal, profile, { setup_step: BrandSetupStep.Complete, draft: true, publish: true }),
    { onSuccess: setProfile },
  );

  if (!profile) return null;

  const complete = isBrandProfileComplete(profile);
  const published = profile.status === BrandProfileStatus.Published;
  const percent = Math.round(brandCompletenessScore(profile) * 100);
  const firstCampaign = profile.campaign_count === 0;

  return (
    <BrandSetupColumns>
      {complete ? (
        <Card className={common.cardRoomy}>
          <CardContent className={styles.done}>
            <CircleCheck className={styles.doneIcon} aria-hidden />
            <h2 className={styles.doneTitle}>{trans("brandSetup.complete.title")}</h2>
            <p className={common.mutedText}>
              {trans("brandSetup.complete.body", { name: profile.brand_name, percent })}
            </p>
          </CardContent>
        </Card>
      ) : (
        <Alert>
          <CircleAlert aria-hidden />
          <AlertTitle>{trans("brandSetup.complete.missingTitle")}</AlertTitle>
          <AlertDescription className={common.stack}>
            <p>{trans("brandSetup.complete.missingBody")}</p>
            <MissingBrandSections profile={profile} />
          </AlertDescription>
        </Alert>
      )}

      <Card size="sm">
        <CardHeader>
          <CardTitle className={common.cardTitleWithIcon}>
            <Rocket className={common.iconMuted} aria-hidden />
            {trans("brandSetup.products.publishTitle")}
          </CardTitle>
          <CardDescription>
            {published
              ? trans("brandSetup.products.published")
              : canPublishBrand(profile)
                ? trans("brandSetup.products.publishCan", { percent })
                : trans("brandSetup.products.publishCannot", {
                    percent,
                    threshold: Math.round(profile.completeness.publish_threshold * 100),
                  })}
          </CardDescription>
        </CardHeader>
        {!published ? (
          <CardContent className={common.stack}>
            <Button
              type="button"
              variant="outline"
              className={styles.publishButton}
              disabled={!canPublishBrand(profile) || publish.isLoading}
              onClick={() => void publish.execute()}
            >
              {publish.isLoading ? <Spinner /> : <Rocket data-icon="inline-start" />}
              {publish.isLoading
                ? trans("brandSetup.products.publishing")
                : trans("brandSetup.products.publish")}
            </Button>
            {publish.error ? <FormError id="publish-error" message={publish.error.message} /> : null}
          </CardContent>
        ) : null}
      </Card>

      <Card size="sm">
        <CardHeader>
          <CardTitle className={common.cardTitleWithIcon}>
            <Megaphone className={common.iconMuted} aria-hidden />
            {trans("brandSetup.complete.campaignTitle")}
          </CardTitle>
          <CardDescription>
            {complete
              ? trans("brandSetup.complete.campaignReady")
              : trans("brandSetup.complete.campaignLocked")}
          </CardDescription>
        </CardHeader>
      </Card>

      <SetupFooter
        onBack={() => goToStep(BrandSetupStep.Products)}
        onContinue={() =>
          navigateTo(
            firstCampaign ? `${paths.dashboard.newCampaign.root}?first=1` : paths.dashboard.newCampaign.root,
          )
        }
        continueLabel={
          firstCampaign
            ? trans("brandSetup.complete.createFirst")
            : trans("brandSetup.complete.createAnother")
        }
        disabled={!complete}
        saving={false}
        extra={
          <Button type="button" variant="ghost" onClick={() => navigateTo(paths.dashboard.brandPortal)}>
            {trans("brandSetup.complete.toPortal")}
            <ArrowRight data-icon="inline-end" />
          </Button>
        }
      />
    </BrandSetupColumns>
  );
}

export { ProfileCompletePage as Component };
