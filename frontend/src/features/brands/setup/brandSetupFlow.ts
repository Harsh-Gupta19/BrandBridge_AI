import { paths } from "@/app/paths";
import { trans, type TranslationKey } from "@/i18n";
import {
  type BrandProfile,
  BrandSetupSection,
  BrandSetupStep,
  SectionStatus,
} from "@/services/Brands/types";

// Brand setup in one place (D01 → D04, then "Profile complete"): the screens, their order,
// which of the three sections each belongs to, and where "Save and continue" / "Back" lead.
// Campaigns are not part of it: the campaign flow opens once the profile is complete.
// Mirrored by the backend's brand setup rules; change both together.

export interface BrandStepConfig {
  step: BrandSetupStep;
  section: BrandSetupSection;
  path: string;
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
}

export interface BrandSectionConfig {
  section: BrandSetupSection;
  number: number;
  titleKey: TranslationKey;
  timeKey: TranslationKey;
  hintKey: TranslationKey;
  /** Share of completeness (15 / 50 / 35 %). */
  weight: number;
  /** Must be done before the profile counts as complete and campaigns open. */
  required: boolean;
}

const setup = paths.dashboard.brandSetup;

export const BRAND_STEPS: BrandStepConfig[] = [
  {
    step: BrandSetupStep.ConnectAccounts,
    section: BrandSetupSection.Connect,
    path: setup.accounts,
    titleKey: "brandSetup.steps.connect.title",
    descriptionKey: "brandSetup.steps.connect.description",
  },
  {
    step: BrandSetupStep.WhatWeFound,
    section: BrandSetupSection.Connect,
    path: setup.found,
    titleKey: "brandSetup.steps.found.title",
    descriptionKey: "brandSetup.steps.found.description",
  },
  {
    step: BrandSetupStep.Company,
    section: BrandSetupSection.Company,
    path: setup.company,
    titleKey: "brandSetup.steps.company.title",
    descriptionKey: "brandSetup.steps.company.description",
  },
  {
    step: BrandSetupStep.Products,
    section: BrandSetupSection.Products,
    path: setup.products,
    titleKey: "brandSetup.steps.products.title",
    descriptionKey: "brandSetup.steps.products.description",
  },
  {
    step: BrandSetupStep.Complete,
    section: BrandSetupSection.Products,
    path: setup.complete,
    titleKey: "brandSetup.steps.complete.title",
    descriptionKey: "brandSetup.steps.complete.description",
  },
];

export const BRAND_SECTIONS: BrandSectionConfig[] = [
  {
    section: BrandSetupSection.Connect,
    number: 1,
    titleKey: "brandSetup.sections.connect.title",
    timeKey: "brandSetup.sections.connect.time",
    hintKey: "brandSetup.sections.connect.hint",
    weight: 0.15,
    // A brand can skip connecting and still finish (V8).
    required: false,
  },
  {
    section: BrandSetupSection.Company,
    number: 2,
    titleKey: "brandSetup.sections.company.title",
    timeKey: "brandSetup.sections.company.time",
    hintKey: "brandSetup.sections.company.hint",
    weight: 0.5,
    required: true,
  },
  {
    section: BrandSetupSection.Products,
    number: 3,
    titleKey: "brandSetup.sections.products.title",
    timeKey: "brandSetup.sections.products.time",
    hintKey: "brandSetup.sections.products.hint",
    weight: 0.35,
    required: true,
  },
];

export const BRAND_PUBLISH_THRESHOLD = 0.6;

export function brandStepConfig(step: BrandSetupStep): BrandStepConfig {
  return BRAND_STEPS.find((config) => config.step === step) ?? BRAND_STEPS[0];
}

export function brandSectionConfig(section: BrandSetupSection): BrandSectionConfig {
  return BRAND_SECTIONS.find((config) => config.section === section) ?? BRAND_SECTIONS[0];
}

export function pathForBrandStep(step: BrandSetupStep) {
  return brandStepConfig(step).path;
}

export function firstBrandStepOf(section: BrandSetupSection): BrandSetupStep {
  return BRAND_STEPS.find((config) => config.section === section)?.step ?? BRAND_STEPS[0].step;
}

/** "What we found" only makes sense when an account was read; a skipped connect goes to Company. */
function isSkipped(step: BrandSetupStep, profile: BrandProfile | null) {
  return step === BrandSetupStep.WhatWeFound && !profile?.social_accounts.length;
}

export function nextBrandStep(
  step: BrandSetupStep,
  profile: BrandProfile | null,
): BrandSetupStep | null {
  const index = BRAND_STEPS.findIndex((config) => config.step === step);
  return (
    BRAND_STEPS.slice(index + 1).find((config) => !isSkipped(config.step, profile))?.step ?? null
  );
}

export function previousBrandStep(
  step: BrandSetupStep,
  profile: BrandProfile | null,
): BrandSetupStep | null {
  const index = BRAND_STEPS.findIndex((config) => config.step === step);
  return (
    BRAND_STEPS.slice(0, Math.max(index, 0))
      .reverse()
      .find((config) => !isSkipped(config.step, profile))?.step ?? null
  );
}

/**
 * Unlike creators, a brand can skip connecting (V8: "a brand that skips connecting can still
 * publish"). Every step opens once a profile exists — created by a connection or by Skip.
 */
export function isBrandStepUnlocked(step: BrandSetupStep, profile: BrandProfile | null) {
  if (step === BrandSetupStep.ConnectAccounts) return true;
  if (!profile) return false;
  return !isSkipped(step, profile);
}

export function resumeBrandStep(profile: BrandProfile | null): BrandSetupStep {
  const step = profile?.setup_step ?? BrandSetupStep.ConnectAccounts;
  // A step this version doesn't know (e.g. the old FIRST_CAMPAIGN) resumes at the end.
  if (!BRAND_STEPS.some((config) => config.step === step)) return BrandSetupStep.Complete;
  return isBrandStepUnlocked(step, profile) ? step : BrandSetupStep.ConnectAccounts;
}

export function brandSectionStatus(
  profile: BrandProfile | null,
  section: BrandSetupSection,
): SectionStatus {
  return (
    profile?.completeness.sections.find((entry) => entry.section === section)?.status ??
    SectionStatus.NotStarted
  );
}

export function brandCompletenessScore(profile: BrandProfile | null) {
  return profile?.completeness.score ?? 0;
}

export function canPublishBrand(profile: BrandProfile | null) {
  return (
    brandCompletenessScore(profile) >=
    (profile?.completeness.publish_threshold ?? BRAND_PUBLISH_THRESHOLD)
  );
}

/**
 * The profile is complete when every required section (Company, Products) is done. Only then
 * can the brand create campaigns; completeness and publishing don't depend on campaigns.
 */
export function isBrandProfileComplete(profile: BrandProfile | null) {
  return BRAND_SECTIONS.every(
    ({ section, required }) => !required || brandSectionStatus(profile, section) === SectionStatus.Done,
  );
}

/** Required sections still open, in order (for "finish these first"). */
export function missingBrandSections(profile: BrandProfile | null): BrandSectionConfig[] {
  return BRAND_SECTIONS.filter(
    ({ section, required }) => required && brandSectionStatus(profile, section) !== SectionStatus.Done,
  );
}

/** First section not yet done; the hub and the meter mark it "Next". */
export function nextOpenBrandSection(profile: BrandProfile | null): BrandSetupSection | null {
  return (
    BRAND_SECTIONS.find(
      ({ section }) => brandSectionStatus(profile, section) !== SectionStatus.Done,
    )?.section ?? null
  );
}

/**
 * Company fields a complete profile needs — exactly the ones D03 requires. Website, description,
 * logo and GSTIN are optional. Mirrored by the backend's completeness rules.
 */
export const COMPANY_REQUIRED_FIELDS = [
  "brand_name",
  "industry",
  "city",
  "contact_name",
  "contact_email",
] as const;

export type CompanyRequiredField = (typeof COMPANY_REQUIRED_FIELDS)[number];

export function missingCompanyFields(profile: BrandProfile | null): CompanyRequiredField[] {
  return COMPANY_REQUIRED_FIELDS.filter((field) => !profile?.[field]?.trim());
}

/** GSTIN format, as checked by ck_brand_gstin_format. */
export const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/;

/** The brand setup sections as stepper items. */
export function brandStepperItems(profile: BrandProfile | null, current: BrandSetupSection | null) {
  return BRAND_SECTIONS.map(({ section, number, titleKey, timeKey }) => ({
    key: section,
    number,
    title: trans(titleKey),
    time: trans(timeKey),
    done: brandSectionStatus(profile, section) === SectionStatus.Done,
    current: section === current,
    href: isBrandStepUnlocked(firstBrandStepOf(section), profile)
      ? pathForBrandStep(firstBrandStepOf(section))
      : undefined,
  }));
}

