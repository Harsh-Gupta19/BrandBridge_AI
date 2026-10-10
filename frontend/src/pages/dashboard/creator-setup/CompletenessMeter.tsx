import { Circle, CircleCheck, CircleDashed } from "lucide-react";

import { CompletenessBar } from "@/components/CompletenessBar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { categoryLabel, platformName } from "@/features/creators/setup/catalog";
import {
  completenessScore,
  PUBLISH_THRESHOLD,
  SETUP_SECTIONS,
  sectionStatus,
  sectionWeight,
} from "@/features/creators/setup/setupFlow";
import { trans } from "@/i18n";
import { type CreatorProfile, CreatorSetupSection, SectionStatus } from "@/services/Creators/types";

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
            categories: profile.categories.map(categoryLabel).join(", "),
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
  [SectionStatus.Done]: <CircleCheck className="size-4 text-success" aria-hidden />,
  [SectionStatus.InProgress]: <CircleDashed className="size-4 text-warning" aria-hidden />,
  [SectionStatus.NotStarted]: <Circle className="size-4 text-muted-foreground" aria-hidden />,
};

// Right rail: the profile's completeness by section (Done / In progress / +points).
export function CompletenessMeter({ profile }: { profile: CreatorProfile | null }) {
  const score = completenessScore(profile);
  const threshold = profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD;
  const percent = Math.round(score * 100);
  const thresholdPercent = Math.round(threshold * 100);

  return (
    <Card size="sm" className="[--card-spacing:--spacing(5)]">
      <CardHeader className="grid-cols-[1fr_auto] items-baseline">
        <CardTitle className="text-sm">{trans("creatorSetup.meter.title")}</CardTitle>
        <p className="font-heading text-2xl font-bold" aria-live="polite">
          {percent}%
        </p>
      </CardHeader>
      <CardContent className="grid gap-3">
        <div className="grid gap-1">
          <CompletenessBar
            score={score}
            threshold={threshold}
            label={trans("creatorSetup.meter.title")}
          />
          <p className="text-xs text-muted-foreground">
            {score >= threshold
              ? trans("creatorSetup.meter.canPublish", { threshold: thresholdPercent })
              : trans("creatorSetup.meter.needs", {
                  threshold: thresholdPercent,
                  away: thresholdPercent - percent,
                })}
          </p>
        </div>
        <ul className="grid divide-y">
          {SETUP_SECTIONS.map(({ section, titleKey, hintKey }) => {
            const status = sectionStatus(profile, section);
            return (
              <li key={section} className="flex items-start gap-2.5 py-2.5 first:pt-0 last:pb-0">
                <span className="mt-0.5">{icons[status]}</span>
                <span className="grid min-w-0 flex-1 gap-0.5">
                  <span className="text-sm font-medium">{trans(titleKey)}</span>
                  <span className="truncate text-xs text-muted-foreground">
                    {sectionSummary(profile, section) ?? trans(hintKey)}
                  </span>
                </span>
                {status === SectionStatus.Done ? (
                  <Badge className="bg-success/15 text-success">
                    {trans("creatorSetup.meter.done")}
                  </Badge>
                ) : status === SectionStatus.InProgress ? (
                  <Badge className="bg-warning/15 text-warning">
                    {trans("creatorSetup.meter.inProgress")}
                  </Badge>
                ) : (
                  <span className="text-xs text-muted-foreground">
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
