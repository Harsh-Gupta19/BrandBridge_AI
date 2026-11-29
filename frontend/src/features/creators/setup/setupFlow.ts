import { paths } from "@/app/paths";
import type { TranslationKey } from "@/i18n";
import {
  type CreatorProfile,
  CreatorSetupSection,
  CreatorSetupStep,
  SectionStatus,
} from "@/services/Creators/types";

// The creator setup flow in one place: which screens exist, their order, which of the four
// sections each belongs to, and where "Save and continue" / "Back" lead.

export interface SetupStepConfig {
  step: CreatorSetupStep;
  section: CreatorSetupSection;
  path: string;
  /** Header copy for the screen. */
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
}

export interface SetupSectionConfig {
  section: CreatorSetupSection;
  /** 1-based position in the stepper. */
  number: number;
  titleKey: TranslationKey;
  timeKey: TranslationKey;
  /** Shown in the meter when nothing more specific applies. */
  hintKey: TranslationKey;
  /** The "This step" indicator. Empty when the section is a single screen. */
  parts: { step: CreatorSetupStep; labelKey: TranslationKey }[];
}

const setup = paths.dashboard.creatorSetup;

export const SETUP_STEPS: SetupStepConfig[] = [
  {
    step: CreatorSetupStep.ConnectAccounts,
    section: CreatorSetupSection.Connect,
    path: setup.accounts,
    titleKey: "creatorSetup.steps.connectAccounts.title",
    descriptionKey: "creatorSetup.steps.connectAccounts.description",
  },
  {
    step: CreatorSetupStep.FirstSync,
    section: CreatorSetupSection.Connect,
    path: setup.firstSync,
    titleKey: "creatorSetup.steps.firstSync.title",
    descriptionKey: "creatorSetup.steps.firstSync.description",
  },
  {
    step: CreatorSetupStep.Basics,
    section: CreatorSetupSection.Profile,
    path: setup.basics,
    titleKey: "creatorSetup.steps.basics.title",
    descriptionKey: "creatorSetup.steps.basics.description",
  },
  {
    step: CreatorSetupStep.Content,
    section: CreatorSetupSection.Profile,
    path: setup.content,
    titleKey: "creatorSetup.steps.content.title",
    descriptionKey: "creatorSetup.steps.content.description",
  },
  {
    step: CreatorSetupStep.RatesAvailability,
    section: CreatorSetupSection.Rates,
    path: setup.ratesAvailability,
    titleKey: "creatorSetup.steps.ratesAvailability.title",
    descriptionKey: "creatorSetup.steps.ratesAvailability.description",
  },
  {
    step: CreatorSetupStep.Values,
    section: CreatorSetupSection.Values,
    path: setup.values,
    titleKey: "creatorSetup.steps.values.title",
    descriptionKey: "creatorSetup.steps.values.description",
  },
  {
    step: CreatorSetupStep.Review,
    section: CreatorSetupSection.Values,
    path: setup.review,
    titleKey: "creatorSetup.steps.review.title",
    descriptionKey: "creatorSetup.steps.review.description",
  },
];

export const SETUP_SECTIONS: SetupSectionConfig[] = [
  {
    section: CreatorSetupSection.Connect,
    number: 1,
    titleKey: "creatorSetup.sections.connect.title",
    timeKey: "creatorSetup.sections.connect.time",
    hintKey: "creatorSetup.sections.connect.hint",
    parts: [],
  },
  {
    section: CreatorSetupSection.Profile,
    number: 2,
    titleKey: "creatorSetup.sections.profile.title",
    timeKey: "creatorSetup.sections.profile.time",
    hintKey: "creatorSetup.sections.profile.hint",
    parts: [
      { step: CreatorSetupStep.Basics, labelKey: "creatorSetup.parts.basics" },
      { step: CreatorSetupStep.Content, labelKey: "creatorSetup.parts.content" },
    ],
  },
  {
    section: CreatorSetupSection.Rates,
    number: 3,
    titleKey: "creatorSetup.sections.rates.title",
    timeKey: "creatorSetup.sections.rates.time",
    hintKey: "creatorSetup.sections.rates.hint",
    parts: [],
  },
  {
    section: CreatorSetupSection.Values,
    number: 4,
    titleKey: "creatorSetup.sections.values.title",
    timeKey: "creatorSetup.sections.values.time",
    hintKey: "creatorSetup.sections.values.hint",
    parts: [
      { step: CreatorSetupStep.Values, labelKey: "creatorSetup.parts.values" },
      { step: CreatorSetupStep.Review, labelKey: "creatorSetup.parts.review" },
    ],
  },
];

export function stepConfig(step: CreatorSetupStep): SetupStepConfig {
  return SETUP_STEPS.find((config) => config.step === step) ?? SETUP_STEPS[0];
}

export function sectionConfig(section: CreatorSetupSection): SetupSectionConfig {
  return SETUP_SECTIONS.find((config) => config.section === section) ?? SETUP_SECTIONS[0];
}

export function pathForStep(step: CreatorSetupStep) {
  return stepConfig(step).path;
}

export function firstStepOf(section: CreatorSetupSection): CreatorSetupStep {
  return SETUP_STEPS.find((config) => config.section === section)?.step ?? SETUP_STEPS[0].step;
}

/** First Sync only makes sense when an account was read; a manual profile skips it. */
function isSkipped(step: CreatorSetupStep, profile: CreatorProfile | null) {
  return step === CreatorSetupStep.FirstSync && !profile?.social_accounts.length;
}

/** Where "Save and continue" goes. `null` after the last screen. */
export function nextStep(
  step: CreatorSetupStep,
  profile: CreatorProfile | null,
): CreatorSetupStep | null {
  const index = SETUP_STEPS.findIndex((config) => config.step === step);
  return (
    SETUP_STEPS.slice(index + 1).find((config) => !isSkipped(config.step, profile))?.step ?? null
  );
}

/** Where "Back" goes. `null` on the first screen. */
export function previousStep(
  step: CreatorSetupStep,
  profile: CreatorProfile | null,
): CreatorSetupStep | null {
  const index = SETUP_STEPS.findIndex((config) => config.step === step);
  return (
    SETUP_STEPS.slice(0, Math.max(index, 0))
      .reverse()
      .find((config) => !isSkipped(config.step, profile))?.step ?? null
  );
}

/** At least one social account connected: the rest of setup opens up. */
export function hasConnectedAccount(profile: CreatorProfile | null) {
  return Boolean(profile?.social_accounts.length);
}

/** Every step after "Connect accounts" needs a connected account (the API enforces it too). */
export function isStepUnlocked(step: CreatorSetupStep, profile: CreatorProfile | null) {
  return step === CreatorSetupStep.ConnectAccounts || hasConnectedAccount(profile);
}

/** The screen a creator lands on from the home hub. */
export function resumeStep(profile: CreatorProfile | null): CreatorSetupStep {
  const step = profile?.setup_step ?? CreatorSetupStep.ConnectAccounts;
  return isStepUnlocked(step, profile) ? step : CreatorSetupStep.ConnectAccounts;
}

export function sectionStatus(
  profile: CreatorProfile | null,
  section: CreatorSetupSection,
): SectionStatus {
  return (
    profile?.completeness.sections.find((entry) => entry.section === section)?.status ??
    SectionStatus.NotStarted
  );
}

export function sectionWeight(profile: CreatorProfile | null, section: CreatorSetupSection) {
  const weights: Record<CreatorSetupSection, number> = {
    [CreatorSetupSection.Connect]: 0.2,
    [CreatorSetupSection.Profile]: 0.3,
    [CreatorSetupSection.Rates]: 0.3,
    [CreatorSetupSection.Values]: 0.2,
  };
  return (
    profile?.completeness.sections.find((entry) => entry.section === section)?.weight ??
    weights[section]
  );
}

/** The first section that isn't done; the hub and the meter mark it "Next". */
export function nextOpenSection(profile: CreatorProfile | null): CreatorSetupSection | null {
  return (
    SETUP_SECTIONS.find(({ section }) => sectionStatus(profile, section) !== SectionStatus.Done)
      ?.section ?? null
  );
}

/**
 * The step to send with a save from My profile (B13), e.g. the Discoverable switch. The API needs
 * a `setup_step`: it marks that step done and moves `setup_step` on to the step after it, never
 * back (creator_setup.advance; after the last step it stays on Review). A step that is already
 * done, and whose next step is not past the current one, changes neither. `null` when no such
 * step exists (the switch is then shown read-only).
 */
export function discoverableSaveStep(profile: CreatorProfile): CreatorSetupStep | null {
  const order = (step: CreatorSetupStep) => SETUP_STEPS.findIndex((config) => config.step === step);
  const current = order(profile.setup_step);
  return (
    SETUP_STEPS.map((config) => config.step).find(
      (step) =>
        profile.completed_steps.includes(step) &&
        order(nextStep(step, profile) ?? CreatorSetupStep.Review) <= current,
    ) ?? null
  );
}

export const PUBLISH_THRESHOLD = 0.6;

export function completenessScore(profile: CreatorProfile | null) {
  return profile?.completeness.score ?? 0;
}

export function canPublish(profile: CreatorProfile | null) {
  return (
    completenessScore(profile) >= (profile?.completeness.publish_threshold ?? PUBLISH_THRESHOLD)
  );
}
