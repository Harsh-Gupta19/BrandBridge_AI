import { paths } from "@/app/paths";
import { trans, type TranslationKey } from "@/i18n";
import {
  type Campaign,
  CampaignObjective,
  CampaignStatus,
  CampaignStep,
  CompetitorAction,
  CompetitorAssociation,
  Deliverable,
  DiscoveryMode,
  type ExtractedField,
} from "@/services/Campaigns/types";
import { Platform } from "@/services/Creators/types";

// The new-campaign flow (D07 → D09): its three screens, where each leads, and the option lists.

export const CAMPAIGN_STEPS: {
  step: CampaignStep;
  number: number;
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
}[] = [
  {
    step: CampaignStep.Describe,
    number: 1,
    titleKey: "campaign.steps.describe.title",
    descriptionKey: "campaign.steps.describe.description",
  },
  {
    step: CampaignStep.CheckBrief,
    number: 2,
    titleKey: "campaign.steps.check.title",
    descriptionKey: "campaign.steps.check.description",
  },
  {
    step: CampaignStep.Shortlist,
    number: 3,
    titleKey: "campaign.steps.shortlist.title",
    descriptionKey: "campaign.steps.shortlist.description",
  },
];

export function campaignStepConfig(step: CampaignStep) {
  return CAMPAIGN_STEPS.find((config) => config.step === step) ?? CAMPAIGN_STEPS[0];
}

/** Where a campaign's screen lives; Describe without an id is a new campaign. */
export function pathForCampaignStep(step: CampaignStep, campaignId?: string | null) {
  const routes = paths.dashboard.newCampaign;
  if (!campaignId) return routes.describe();
  switch (step) {
    case CampaignStep.Describe:
      return routes.describe(campaignId);
    case CampaignStep.CheckBrief:
      return routes.review(campaignId);
    case CampaignStep.Shortlist:
      return routes.discovery(campaignId);
  }
}

const order = (status: CampaignStatus) =>
  [
    CampaignStatus.Draft,
    CampaignStatus.Parsed,
    CampaignStatus.Ready,
    CampaignStatus.Published,
  ].indexOf(status);

/** A step opens once the campaign has got that far: D08 needs a read brief, D09 a confirmed one. */
export function isCampaignStepUnlocked(step: CampaignStep, campaign: Campaign | null) {
  if (step === CampaignStep.Describe) return true;
  if (!campaign) return false;
  const reached = order(campaign.status);
  if (reached < 0) return true; // paused / closed / archived: everything was done once
  return step === CampaignStep.CheckBrief ? reached >= 1 : reached >= 2;
}

export const MIN_BRIEF_WORDS = 15;
export const BRIEF_MAX = 4000;

export function wordCount(text: string) {
  return text.trim().split(/\s+/).filter(Boolean).length;
}

/**
 * The example brief on D07, written around the brand's own product and city so it reads as a
 * template for this campaign, not someone else's. Only ever a placeholder or a starting draft.
 */
export function exampleBrief(productName: string | null, city: string | null) {
  return trans("campaign.describe.exampleBrief", {
    product: productName?.trim() || trans("campaign.describe.exampleProduct"),
    city: city?.split(",")[0].trim() || trans("campaign.describe.exampleCity"),
  });
}

/** Confidence at or above this renders "Sure"; below renders "Please check" (D08). */
export const SURE_CONFIDENCE = 0.85;

// ---- Option lists -------------------------------------------------------------

export const DELIVERABLES: { value: Deliverable; platform: Platform; labelKey: TranslationKey }[] =
  [
    { value: Deliverable.InstagramReel, platform: Platform.Instagram, labelKey: "campaign.deliverables.INSTAGRAM_REEL" },
    { value: Deliverable.InstagramStory, platform: Platform.Instagram, labelKey: "campaign.deliverables.INSTAGRAM_STORY" },
    { value: Deliverable.InstagramPost, platform: Platform.Instagram, labelKey: "campaign.deliverables.INSTAGRAM_POST" },
    { value: Deliverable.InstagramCarousel, platform: Platform.Instagram, labelKey: "campaign.deliverables.INSTAGRAM_CAROUSEL" },
    { value: Deliverable.YouTubeVideo, platform: Platform.YouTube, labelKey: "campaign.deliverables.YOUTUBE_VIDEO" },
    { value: Deliverable.YouTubeShort, platform: Platform.YouTube, labelKey: "campaign.deliverables.YOUTUBE_SHORT" },
    { value: Deliverable.YouTubeLive, platform: Platform.YouTube, labelKey: "campaign.deliverables.YOUTUBE_LIVE" },
    { value: Deliverable.BlueskyPost, platform: Platform.Bluesky, labelKey: "campaign.deliverables.BLUESKY_POST" },
  ];

export function deliverableLabel(value: Deliverable) {
  const entry = DELIVERABLES.find((item) => item.value === value);
  return entry ? trans(entry.labelKey) : value;
}

export const CAMPAIGN_PLATFORMS = [Platform.Instagram, Platform.YouTube, Platform.Bluesky];

export const OBJECTIVES: { value: CampaignObjective; labelKey: TranslationKey }[] = [
  { value: CampaignObjective.Awareness, labelKey: "campaign.objectives.AWARENESS" },
  { value: CampaignObjective.Launch, labelKey: "campaign.objectives.LAUNCH" },
  { value: CampaignObjective.Sales, labelKey: "campaign.objectives.SALES" },
  { value: CampaignObjective.Content, labelKey: "campaign.objectives.CONTENT" },
];

export const GEOGRAPHIES = [
  "India",
  "Mumbai",
  "Delhi NCR",
  "Bengaluru",
  "Pune",
  "Hyderabad",
  "Chennai",
  "Kolkata",
  "Tier 2 cities",
];

export const CAMPAIGN_LANGUAGES = ["en", "hi", "mr", "ta", "te", "bn", "kn"];

/** D09 presets, one per DiscoveryMode. */
export const DISCOVERY_PRESETS: {
  mode: DiscoveryMode;
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
}[] = [
  {
    mode: DiscoveryMode.Conventional,
    titleKey: "campaign.presets.CONVENTIONAL.title",
    descriptionKey: "campaign.presets.CONVENTIONAL.description",
  },
  {
    mode: DiscoveryMode.Adjacent,
    titleKey: "campaign.presets.ADJACENT.title",
    descriptionKey: "campaign.presets.ADJACENT.description",
  },
  {
    mode: DiscoveryMode.FreshToVertical,
    titleKey: "campaign.presets.FRESH_TO_VERTICAL.title",
    descriptionKey: "campaign.presets.FRESH_TO_VERTICAL.description",
  },
  {
    mode: DiscoveryMode.NoPreference,
    titleKey: "campaign.presets.NO_PREFERENCE.title",
    descriptionKey: "campaign.presets.NO_PREFERENCE.description",
  },
];

export const LOOKBACK_OPTIONS = [30, 90, 180, 365];

export const ASSOCIATIONS: { value: CompetitorAssociation; labelKey: TranslationKey }[] = [
  { value: CompetitorAssociation.PaidPartnership, labelKey: "campaign.competitors.association.PAID_PARTNERSHIP" },
  { value: CompetitorAssociation.AnyMention, labelKey: "campaign.competitors.association.ANY_MENTION" },
];

export const ACTIONS: { value: CompetitorAction; labelKey: TranslationKey }[] = [
  { value: CompetitorAction.Exclude, labelKey: "campaign.competitors.action.EXCLUDE" },
  { value: CompetitorAction.Flag, labelKey: "campaign.competitors.action.FLAG" },
];

export const EXTRACTED_FIELD_KEYS: Record<ExtractedField, TranslationKey> = {
  objective: "campaign.check.fields.objective",
  budget: "campaign.check.fields.budget",
  dates: "campaign.check.fields.dates",
  deliverables: "campaign.check.fields.deliverables",
  platforms: "campaign.check.fields.platforms",
  geographies: "campaign.check.fields.geographies",
  audience_age: "campaign.check.fields.audience_age",
  languages: "campaign.check.fields.languages",
  min_followers: "campaign.check.fields.min_followers",
  max_rate: "campaign.check.fields.max_rate",
  categories: "campaign.check.fields.categories",
  rules: "campaign.check.fields.rules",
  exclusivity: "campaign.check.fields.exclusivity",
  competitors: "campaign.check.fields.competitors",
};
