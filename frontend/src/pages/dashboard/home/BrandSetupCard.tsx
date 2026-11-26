import { ArrowRight, Building2, Circle, CircleCheck, CircleDashed, Timer } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { switchActiveRole } from "@/features/auth/session";
import {
  BRAND_PUBLISH_THRESHOLD,
  BRAND_SECTIONS,
  brandCompletenessScore,
  brandSectionStatus,
  firstBrandStepOf,
  isBrandStepUnlocked,
  nextOpenBrandSection,
  pathForBrandStep,
  resumeBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import { formatDateTime, initials } from "@/features/creators/setup/format";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import {
  type BrandProfile,
  BrandProfileStatus,
  BrandSetupSection,
  SectionStatus,
} from "@/services/Brands/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./SetupCard.module.scss";

const checklistKeys: Record<BrandSetupSection, TranslationKey> = {
  [BrandSetupSection.Connect]: "home.brand.checklist.connect",
  [BrandSetupSection.Company]: "home.brand.checklist.company",
  [BrandSetupSection.Products]: "home.brand.checklist.products",
};

const statusIcon = {
  [SectionStatus.Done]: <CircleCheck className={common.iconSuccess} aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className={common.iconWarning} aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className={common.iconMuted} aria-hidden />,
};

// A03 brand card: the brand profile's three steps, how complete it is, and where to pick up.
export function BrandSetupCard({ profile }: { profile: BrandProfile | null }) {
  const { navigateTo } = useAppNavigate();

  const status = profile?.status ?? BrandProfileStatus.NotStarted;
  const published = status === BrandProfileStatus.Published;
  const score = brandCompletenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? BRAND_PUBLISH_THRESHOLD;
  const percent = Math.round(score * 100);
  const next = nextOpenBrandSection(profile);
  const doneCount = BRAND_SECTIONS.filter(
    ({ section }) => brandSectionStatus(profile, section) === SectionStatus.Done,
  ).length;

  // A03: switch to the brand role first (stored on the server), then open the page.
  const go = (to: string) => {
    void switchActiveRole("BRAND");
    navigateTo(to);
  };

  const badge = {
    [BrandProfileStatus.NotStarted]: <Badge variant="secondary">{trans("home.status.notStarted")}</Badge>,
    [BrandProfileStatus.Draft]: <Badge className={common.badgeWarning}>{trans("home.status.inProgress")}</Badge>,
    [BrandProfileStatus.Published]: <Badge className={common.badgeSuccess}>{trans("home.status.published")}</Badge>,
  }[status];

  return (
    <Card className={styles.card}>
      <CardHeader className={styles.header}>
        <Avatar size="lg" className={mergeClassProp(styles.avatar, styles.brandAvatar)}>
          {profile?.logo_uri ? <AvatarImage src={profile.logo_uri} alt="" /> : null}
          <AvatarFallback className={styles.brandAvatarFallback}>
            {profile?.brand_name ? initials(profile.brand_name) : <Building2 className={common.iconLarge} aria-hidden />}
          </AvatarFallback>
        </Avatar>
        <h2 className={styles.title}>
          {profile?.brand_name
            ? trans("home.brand.titleNamed", { name: profile.brand_name })
            : trans("home.brand.title")}
        </h2>
        <div className={styles.statusBadge}>{badge}</div>
        <p className={styles.subline}>
          {profile
            ? `${trans("home.creator.stepsDone", { done: doneCount, total: BRAND_SECTIONS.length })} · ${trans("home.creator.lastEdited", { when: formatDateTime(profile.updated_at) })}`
            : trans("home.brand.subline")}
        </p>
      </CardHeader>

      <CardContent className={styles.body}>
        <div className={styles.progress}>
          <p className={styles.percentLine}>
            <span className={styles.percent}>{percent}%</span>
            <span className={styles.percentHint}>
              {trans("home.percentComplete", { threshold: Math.round(threshold * 100) })}
            </span>
          </p>
          <CompletenessBar score={score} threshold={threshold} label={trans("brandSetup.meter.title")} />
        </div>
        <ul className={styles.checklist} aria-label={trans("home.checklistLabel")}>
          {BRAND_SECTIONS.map(({ section, titleKey }) => {
            const state = brandSectionStatus(profile, section);
            const isNext = section === next && !published;
            const reachable = isBrandStepUnlocked(firstBrandStepOf(section), profile);
            const row = (
              <>
                {isNext && state === SectionStatus.NotStarted ? (
                  <CircleDashed className={styles.nextIcon} aria-hidden />
                ) : (
                  statusIcon[state]
                )}
                <span
                  className={mergeClassProp(
                    styles.stepLabel,
                    state === SectionStatus.Done && styles.stepLabelDone,
                    isNext && styles.stepNextText,
                  )}
                >
                  {trans(checklistKeys[section])}
                </span>
                {isNext ? <Badge>{trans("home.next")}</Badge> : null}
                <span className={styles.stepSection}>{trans(titleKey)}</span>
              </>
            );
            return (
              <li key={section}>
                {reachable ? (
                  <Link
                    to={pathForBrandStep(firstBrandStepOf(section))}
                    onClick={() => void switchActiveRole("BRAND")}
                    className={mergeClassProp(styles.step, styles.stepLink, isNext && styles.stepNext)}
                  >
                    {row}
                  </Link>
                ) : (
                  <div className={mergeClassProp(styles.step, isNext && styles.stepNext)}>{row}</div>
                )}
              </li>
            );
          })}
        </ul>
        {!profile ? (
          <p className={styles.timeHint}>
            <Timer className={common.icon} aria-hidden />
            {trans("home.brand.timeHint")}
          </p>
        ) : null}
      </CardContent>

      <CardFooter className={styles.footer}>
        <Button
          size="lg"
          onClick={() =>
            go(published ? paths.dashboard.brandPortal : pathForBrandStep(resumeBrandStep(profile)))
          }
        >
          {published
            ? trans("home.brand.openHome")
            : profile
              ? trans("home.brand.continue")
              : trans("home.brand.start")}
          <ArrowRight data-icon="inline-end" />
        </Button>
        <span className={common.hint}>
          {published
            ? trans("home.brand.live")
            : !profile
              ? trans("home.brand.startsWith")
              : score >= threshold
                ? trans("home.creator.canPublish")
                : trans("home.creator.toPublish", { points: Math.round((threshold - score) * 100) })}
        </span>
      </CardFooter>
    </Card>
  );
}
