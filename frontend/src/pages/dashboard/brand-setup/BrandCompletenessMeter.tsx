import {
  CompletenessCard,
  type CompletenessSectionState,
} from "@/components/setup/CompletenessCard";
import {
  BRAND_PUBLISH_THRESHOLD,
  BRAND_SECTIONS,
  brandCompletenessScore,
  brandSectionStatus,
} from "@/features/brands/setup/brandSetupFlow";
import { industryLabel } from "@/features/brands/setup/catalog";
import { platformName } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import {
  type BrandProfile,
  BrandProductStatus,
  BrandSetupSection,
  BrandSetupStep,
  SectionStatus,
} from "@/services/Brands/types";

function summary(profile: BrandProfile | null, section: BrandSetupSection): string | null {
  if (!profile) return null;
  switch (section) {
    case BrandSetupSection.Connect:
      if (profile.social_accounts.length) {
        return trans("brandSetup.meter.summary.connected", {
          platforms: profile.social_accounts.map((a) => platformName(a.platform)).join(" · "),
        });
      }
      return profile.completed_steps.includes(BrandSetupStep.ConnectAccounts)
        ? trans("brandSetup.meter.summary.skipped")
        : null;
    case BrandSetupSection.Company:
      return profile.industry && profile.city
        ? trans("brandSetup.meter.summary.company", {
            industry: industryLabel(profile.industry),
            city: profile.city,
          })
        : null;
    case BrandSetupSection.Products: {
      const count = profile.products.filter((p) => p.status === BrandProductStatus.Active).length;
      if (!count) return null;
      if (profile.documents.length) {
        return count === 1
          ? trans("brandSetup.meter.summary.productWithGuide")
          : trans("brandSetup.meter.summary.productsWithGuide", { count });
      }
      return count === 1
        ? trans("brandSetup.meter.summary.product")
        : trans("brandSetup.meter.summary.products", { count });
    }
  }
}

const states: Record<SectionStatus, CompletenessSectionState> = {
  [SectionStatus.Done]: "done",
  [SectionStatus.InProgress]: "inProgress",
  [SectionStatus.NotStarted]: "notStarted",
};

// Right rail of brand setup: completeness by section (15 / 50 / 35 %).
export function BrandCompletenessMeter({ profile }: { profile: BrandProfile | null }) {
  return (
    <CompletenessCard
      title={trans("brandSetup.meter.title")}
      score={brandCompletenessScore(profile)}
      threshold={profile?.completeness.publish_threshold ?? BRAND_PUBLISH_THRESHOLD}
      sections={BRAND_SECTIONS.map(({ section, titleKey, hintKey, weight }) => ({
        key: section,
        title: trans(titleKey),
        summary: summary(profile, section) ?? trans(hintKey),
        state: states[brandSectionStatus(profile, section)],
        weight:
          profile?.completeness.sections.find((entry) => entry.section === section)?.weight ??
          weight,
      }))}
    />
  );
}
