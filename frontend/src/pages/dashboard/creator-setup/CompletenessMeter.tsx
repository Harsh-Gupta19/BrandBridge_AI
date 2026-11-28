import { Circle, CircleCheck, CircleDashed } from "lucide-react";

import { CompletenessBar } from "@/components/CompletenessBar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { categoryLabel, platformName } from "@/features/creators/setup/catalog";
import { toTaxonomyIds } from "@/features/taxonomy/categories";
import {
  completenessScore,
  PUBLISH_THRESHOLD,
  SETUP_SECTIONS,
  sectionStatus,
  sectionWeight,
} from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import { type CreatorProfile, CreatorSetupSection, SectionStatus } from "@/services/Creators/types";
import common from "@/common.module.scss";

import styles from "./CompletenessMeter.module.scss";

/** One plain line per section: what's there, or what's missing. */
function sectionSummary(
  profile: CreatorProfile | null,
  section: CreatorSetupSection,
): string | null {
  if (!profile) return null;
  const prefs = profile.preferences;
  switch (section) {
    case CreatorSetupSection.Connect:
      return profile.social_accounts.length
        ? trans("creatorSetup.meter.summary.connected", {
            platforms: profile.social_accounts
              .map((account) => platformName(account.platform))
              .join(" · "),
          })
        : trans("creatorSetup.meter.summary.manual");
    case CreatorSetupSection.Profile: {
      const formats = profile.content_formats.length + profile.custom_formats.length;
      return profile.categories.length
        ? trans("creatorSetup.meter.summary.profile", {
            categories: toTaxonomyIds(profile.categories).ids.map(categoryLabel).join(", "),
            count: formats,
          })
        : null;
    }
    case CreatorSetupSection.Rates: {
      const priced = profile.rate_card.filter((item) => item.offered && item.rate_amount).length;
      if (!priced) return null;
      return prefs.max_campaigns_month != null
        ? trans("creatorSetup.meter.summary.rates", {
            count: priced,
            capacity: prefs.max_campaigns_month,
          })
        : trans("creatorSetup.meter.summary.ratesNoCapacity", { count: priced });
    }
    case CreatorSetupSection.Values:
      if (prefs.excluded_categories.length) {
        return trans("creatorSetup.meter.summary.values", {
          count: prefs.excluded_categories.length,
        });
      }
      return prefs.values_statement ? trans("creatorSetup.meter.summary.valuesStatement") : null;
  }
}

const icons = {
  [SectionStatus.Done]: <CircleCheck className={common.iconSuccess} aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className={common.iconWarning} aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className={common.iconMuted} aria-hidden />,
};

// Right rail: the profile's completeness by section (Done / In progress / +points).
export function CompletenessMeter({ profile }: { profile: CreatorProfile | null }) {
  const score = completenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD;
  const percent = Math.round(score * 100);
  const thresholdPercent = Math.round(threshold * 100);

  return (
    <Card size="sm">
      <CardHeader className={styles.header}>
        <CardTitle className={styles.title}>{trans("creatorSetup.meter.title")}</CardTitle>
        <p className={styles.percent} aria-live="polite">
          {percent}%
        </p>
      </CardHeader>
      <CardContent className={common.stack}>
        <div className={common.stackTight}>
          <CompletenessBar
            score={score}
            threshold={threshold}
            label={trans("creatorSetup.meter.title")}
          />
          <p className={common.hint}>
            {score >= threshold
              ? trans("creatorSetup.meter.canPublish", { threshold: thresholdPercent })
              : trans("creatorSetup.meter.needs", {
                  threshold: thresholdPercent,
                  away: thresholdPercent - percent,
                })}
          </p>
        </div>
        <ul className={styles.sections}>
          {SETUP_SECTIONS.map(({ section, titleKey, hintKey }) => {
            const status = sectionStatus(profile, section);
            return (
              <li key={section} className={styles.section}>
                <span className={styles.sectionIcon}>{icons[status]}</span>
                <span className={common.textColumn}>
                  <span className={styles.sectionTitle}>{trans(titleKey)}</span>
                  <span className={styles.sectionSummary}>
                    {sectionSummary(profile, section) ?? trans(hintKey)}
                  </span>
                </span>
                {status === SectionStatus.Done ? (
                  <Badge className={common.badgeSuccess}>
                    {trans("creatorSetup.meter.done")}
                  </Badge>
                ) : status === SectionStatus.InProgress ? (
                  <Badge className={common.badgeWarning}>
                    {trans("creatorSetup.meter.inProgress")}
                  </Badge>
                ) : (
                  <span className={common.hint}>
                    {trans("creatorSetup.meter.points", {
                      points: Math.round(sectionWeight(profile, section) * 100),
                    })}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}
