import {
  CompletenessCard,
  type CompletenessSectionState,
} from "@/components/setup/CompletenessCard";
import { categoryLabel } from "@/features/creators/setup/catalog";
import {
  completenessScore,
  PUBLISH_THRESHOLD,
  SETUP_SECTIONS,
  sectionStatus,
  sectionWeight,
} from "@/features/creators/setup/setupFlow";
import { platformName } from "@/features/social/platforms";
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

const states: Record<SectionStatus, CompletenessSectionState> = {
  [SectionStatus.Done]: "done",
  [SectionStatus.InProgress]: "inProgress",
  [SectionStatus.NotStarted]: "notStarted",
};

// Right rail: the creator profile's completeness by section.
export function CompletenessMeter({ profile }: { profile: CreatorProfile | null }) {
  return (
    <CompletenessCard
      title={trans("creatorSetup.meter.title")}
      score={completenessScore(profile)}
      threshold={profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD}
      sections={SETUP_SECTIONS.map(({ section, titleKey, hintKey }) => ({
        key: section,
        title: trans(titleKey),
        summary: sectionSummary(profile, section) ?? trans(hintKey),
        state: states[sectionStatus(profile, section)],
        weight: sectionWeight(profile, section),
      }))}
    />
  );
}
