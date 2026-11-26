import { EyeOff, ListChecks, Lock, LockOpen } from "lucide-react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { BRAND_PUBLISH_THRESHOLD, brandCompletenessScore } from "@/features/brands/setup/brandSetupFlow";
import { PUBLISH_THRESHOLD } from "@/features/creators/setup/setupFlow";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { creatorService } from "@/services/Creators/creatorService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { BrandDashboard } from "./BrandDashboard";
import { BrandSetupCard } from "./BrandSetupCard";
import { CreatorDashboard } from "./CreatorDashboard";
import { CreatorSetupCard, CreatorSetupCardSkeleton } from "./CreatorSetupCard";

import styles from "./HomePage.module.scss";

const openNow: TranslationKey[] = [
  "home.whileSettingUp.open.wall",
  "home.whileSettingUp.open.browse",
  "home.whileSettingUp.open.edit",
];
const unlocks: TranslationKey[] = [
  "home.whileSettingUp.locked.matched",
  "home.whileSettingUp.locked.invites",
  "home.whileSettingUp.locked.found",
];

// A03 · Setup hub. One checklist per role the user holds, and where to pick up.
export function HomePage() {
  const user = useAuthStore((state) => state.user);
  const isCreator = Boolean(user?.roles.includes("CREATOR"));
  const isBrand = Boolean(user?.roles.includes("BRAND"));
  const both = isCreator && isBrand;

  const creatorProfile = useApi(creatorService.getMine, { immediate: isCreator });
  const brandProfile = useApi(brandService.getMine, { immediate: isBrand });

  // B10: a creator whose profile is at least 60 % complete gets the dashboard, not the checklist.
  const activeRole = useAuthStore((state) => state.activeRole);
  const viewingAs = activeRole ?? user?.roles[0];
  const creator = creatorProfile.data;
  if (viewingAs === "CREATOR" && creator && creator.completeness.score >= PUBLISH_THRESHOLD) {
    return <CreatorDashboard profile={creator} />;
  }
  // D05: the same for a brand whose profile is at least 60 % complete.
  const brand = brandProfile.data;
  const brandThreshold = brand?.completeness.publish_threshold ?? BRAND_PUBLISH_THRESHOLD;
  if (viewingAs === "BRAND" && brand && brandCompletenessScore(brand) >= brandThreshold) {
    return <BrandDashboard profile={brand} />;
  }

  const title = both
    ? trans("home.titleBoth")
    : isBrand
      ? trans("home.titleBrand")
      : trans("home.titleCreator");

  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <p className={mergeClassProp(common.pageEyebrow, styles.eyebrow)}>
          {trans("home.eyebrow")}
        </p>
        <h1 className={common.pageTitle}>{title}</h1>
        <p className={common.pageDescription}>
          {both ? trans("home.subtitleBoth") : trans("home.subtitleSingle")}
        </p>
      </header>

      <Alert className={styles.privacyNote}>
        <EyeOff aria-hidden />
        <AlertTitle>{trans("home.privacyTitle")}</AlertTitle>
        <AlertDescription>
          {trans("home.privacyBody", { threshold: Math.round(PUBLISH_THRESHOLD * 100) })}
        </AlertDescription>
      </Alert>

      <div
        role="group"
        className={mergeClassProp(styles.profiles, both && styles.profilesSideBySide)}
        aria-label={trans("home.profilesLabel")}
      >
        {isCreator ? (
          creatorProfile.error ? (
            <ErrorScreen error={creatorProfile.error} onRetry={() => creatorProfile.execute()} />
          ) : creatorProfile.isLoading || creatorProfile.response === undefined ? (
            <CreatorSetupCardSkeleton />
          ) : (
            <CreatorSetupCard profile={creatorProfile.data ?? null} email={user?.email ?? ""} />
          )
        ) : null}
        {isBrand ? (
          brandProfile.error ? (
            <ErrorScreen error={brandProfile.error} onRetry={() => brandProfile.execute()} />
          ) : brandProfile.isLoading || brandProfile.response === undefined ? (
            <CreatorSetupCardSkeleton />
          ) : (
            <BrandSetupCard profile={brandProfile.data ?? null} />
          )
        ) : null}
      </div>

      <Card>
        <CardHeader>
          <CardTitle className={common.row}>
            <ListChecks className={common.iconMuted} aria-hidden />
            {trans("home.whileSettingUp.title")}
          </CardTitle>
        </CardHeader>
        <CardContent className={mergeClassProp(styles.whileSettingUp, both && styles.whileSettingUpWide)}>
          <div className={styles.featureList}>
            <p className={common.eyebrow}>
              {trans("home.whileSettingUp.openNow")}
            </p>
            {openNow.map((key) => (
              <p key={key} className={common.row}>
                <LockOpen className={common.iconSuccess} aria-hidden />
                {trans(key)}
              </p>
            ))}
          </div>
          <div className={styles.featureList}>
            <p className={common.eyebrow}>
              {trans("home.whileSettingUp.unlocks")}
            </p>
            {unlocks.map((key) => (
              <p key={key} className={mergeClassProp(common.row, styles.lockedFeature)}>
                <Lock className={common.icon} aria-hidden />
                {trans(key)}
              </p>
            ))}
          </div>
          {both ? (
            <p className={styles.bothNote}>
              {trans("home.whileSettingUp.bothNote")}
            </p>
          ) : null}
        </CardContent>
      </Card>
    </section>
  );
}

export { HomePage as Component };
