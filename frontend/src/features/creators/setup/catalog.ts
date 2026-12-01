import { categoryName } from "@/features/taxonomy/categories";
import { CATEGORY_OPTIONS } from "@/features/taxonomy/taxonomySnapshot";
import type { TranslationKey } from "@/i18n";
import { trans } from "@/i18n";
import {
  CollaborationType,
  ContentFormat,
  ContentType,
  CreatorGender,
  type CreatorProfile,
  Platform,
  RateFormat,
  type RateCardItem,
  TravelScope,
} from "@/services/Creators/types";

// Option lists for creator setup. Labels are i18n keys; stored values are the stable codes.

export const MAX_CATEGORIES = 4;
// No product cap on topics: this is only the server's own list limit (_clean_list, 30 entries),
// so the chip input stops there instead of the save failing.
export const MAX_TOPICS = 30;
export const HEADLINE_MAX = 80;
export const VALUES_STATEMENT_MAX = 280;
export const CUSTOM_FORMAT_MAX = 40;

export interface PlatformInfo {
  platform: Platform;
  nameKey: TranslationKey;
  /** Instagram and YouTube unlock most of setup; Bluesky is optional. */
  optional: boolean;
  /** Public lookup by handle works without signing in. */
  supportsPublicLookup: boolean;
  /** Can sign in through the platform (OAuth). Bluesky data is public, so it has no sign-in. */
  supportsOAuth: boolean;
  /** What the followers number is called on this platform. */
  audienceKey: TranslationKey;
}

export const PLATFORMS: PlatformInfo[] = [
  {
    platform: Platform.Instagram,
    nameKey: "creatorSetup.platforms.instagram",
    optional: false,
    supportsPublicLookup: false,
    supportsOAuth: true,
    audienceKey: "creatorSetup.metrics.followers",
  },
  {
    platform: Platform.YouTube,
    nameKey: "creatorSetup.platforms.youtube",
    optional: false,
    // A channel's full numbers need the creator's consent; a lookup only finds the channel.
    supportsPublicLookup: false,
    supportsOAuth: true,
    audienceKey: "creatorSetup.metrics.subscribers",
  },
  {
    platform: Platform.Bluesky,
    nameKey: "creatorSetup.platforms.bluesky",
    optional: true,
    supportsPublicLookup: true,
    supportsOAuth: false,
    audienceKey: "creatorSetup.metrics.followers",
  },
  {
    platform: Platform.FACEBOOK,
    nameKey: "creatorSetup.platforms.facebook",
    optional: true,
    supportsPublicLookup: true,
    supportsOAuth: false,
    audienceKey: "creatorSetup.metrics.followers",
  },
];

export function platformInfo(platform: Platform): PlatformInfo {
  return PLATFORMS.find((info) => info.platform === platform) ?? PLATFORMS[0];
}

export function platformName(platform: Platform) {
  return trans(platformInfo(platform).nameKey);
}

/** "84,200 followers" / "46,200 subscribers". */
export function audienceText(platform: Platform, followers: number | null) {
  const count = followers == null ? "—" : new Intl.NumberFormat("en-IN").format(followers);
  return `${count} ${trans(
    platform === Platform.YouTube
      ? "creatorSetup.metrics.subscribersLower"
      : "creatorSetup.metrics.followersLower",
  )}`;
}

export interface ContentFormatInfo {
  format: ContentFormat;
  platform: Platform;
  labelKey: TranslationKey;
  hintKey: TranslationKey;
}

export const CONTENT_FORMATS: ContentFormatInfo[] = [
  {
    format: ContentFormat.InstagramReel,
    platform: Platform.Instagram,
    labelKey: "creatorSetup.formats.instagramReel.label",
    hintKey: "creatorSetup.formats.instagramReel.hint",
  },
  {
    format: ContentFormat.InstagramStory,
    platform: Platform.Instagram,
    labelKey: "creatorSetup.formats.instagramStory.label",
    hintKey: "creatorSetup.formats.instagramStory.hint",
  },
  {
    format: ContentFormat.InstagramCarousel,
    platform: Platform.Instagram,
    labelKey: "creatorSetup.formats.instagramCarousel.label",
    hintKey: "creatorSetup.formats.instagramCarousel.hint",
  },
  {
    format: ContentFormat.InstagramStaticPost,
    platform: Platform.Instagram,
    labelKey: "creatorSetup.formats.instagramStaticPost.label",
    hintKey: "creatorSetup.formats.instagramStaticPost.hint",
  },
  {
    format: ContentFormat.YouTubeLongForm,
    platform: Platform.YouTube,
    labelKey: "creatorSetup.formats.youtubeLongForm.label",
    hintKey: "creatorSetup.formats.youtubeLongForm.hint",
  },
  {
    format: ContentFormat.YouTubeShorts,
    platform: Platform.YouTube,
    labelKey: "creatorSetup.formats.youtubeShorts.label",
    hintKey: "creatorSetup.formats.youtubeShorts.hint",
  },
  {
    format: ContentFormat.BlueskyPost,
    platform: Platform.Bluesky,
    labelKey: "creatorSetup.formats.blueskyPost.label",
    hintKey: "creatorSetup.formats.blueskyPost.hint",
  },
];

export interface RateFormatInfo {
  format: RateFormat;
  platform: Platform;
  contentType: ContentType;
  labelKey: TranslationKey;
  hintKey: TranslationKey;
  /** Offered by default when the creator ticked any of these formats in "What you create". */
  fromFormats: ContentFormat[];
  defaultUsageDays: number;
}

// YouTube integrations and community posts are not priced. Instagram static posts and Stories
// are priced separately (campaigns ask for them separately): the static post keeps its stored
// format name, INSTAGRAM_POST_AND_STORY.
export const RATE_FORMATS: RateFormatInfo[] = [
  {
    format: RateFormat.YouTubeLongForm,
    platform: Platform.YouTube,
    contentType: ContentType.Video,
    labelKey: "creatorSetup.rateFormats.youtubeLongForm.label",
    hintKey: "creatorSetup.rateFormats.youtubeLongForm.hint",
    fromFormats: [ContentFormat.YouTubeLongForm],
    defaultUsageDays: 90,
  },
  {
    format: RateFormat.YouTubeShorts,
    platform: Platform.YouTube,
    contentType: ContentType.Short,
    labelKey: "creatorSetup.rateFormats.youtubeShorts.label",
    hintKey: "creatorSetup.rateFormats.youtubeShorts.hint",
    fromFormats: [ContentFormat.YouTubeShorts],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.YouTubeLive,
    platform: Platform.YouTube,
    contentType: ContentType.Other,
    labelKey: "creatorSetup.rateFormats.youtubeLive.label",
    hintKey: "creatorSetup.rateFormats.youtubeLive.hint",
    fromFormats: [],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.InstagramReel,
    platform: Platform.Instagram,
    contentType: ContentType.Reel,
    labelKey: "creatorSetup.rateFormats.instagramReel.label",
    hintKey: "creatorSetup.rateFormats.instagramReel.hint",
    fromFormats: [ContentFormat.InstagramReel],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.InstagramPostAndStory,
    platform: Platform.Instagram,
    contentType: ContentType.Post,
    labelKey: "creatorSetup.rateFormats.instagramPostAndStory.label",
    hintKey: "creatorSetup.rateFormats.instagramPostAndStory.hint",
    fromFormats: [ContentFormat.InstagramStaticPost],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.InstagramStory,
    platform: Platform.Instagram,
    contentType: ContentType.Story,
    labelKey: "creatorSetup.rateFormats.instagramStory.label",
    hintKey: "creatorSetup.rateFormats.instagramStory.hint",
    fromFormats: [ContentFormat.InstagramStory],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.InstagramCarousel,
    platform: Platform.Instagram,
    contentType: ContentType.Carousel,
    labelKey: "creatorSetup.rateFormats.instagramCarousel.label",
    hintKey: "creatorSetup.rateFormats.instagramCarousel.hint",
    fromFormats: [ContentFormat.InstagramCarousel],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.InstagramLive,
    platform: Platform.Instagram,
    contentType: ContentType.Other,
    labelKey: "creatorSetup.rateFormats.instagramLive.label",
    hintKey: "creatorSetup.rateFormats.instagramLive.hint",
    fromFormats: [],
    defaultUsageDays: 30,
  },
  {
    format: RateFormat.BlueskyPost,
    platform: Platform.Bluesky,
    contentType: ContentType.Post,
    labelKey: "creatorSetup.rateFormats.blueskyPost.label",
    hintKey: "creatorSetup.rateFormats.blueskyPost.hint",
    fromFormats: [ContentFormat.BlueskyPost],
    defaultUsageDays: 30,
  },
];

export function rateFormatInfo(format: RateFormat) {
  return RATE_FORMATS.find((info) => info.format === format);
}

/** Stable id for a rate row; bundles point at rows with it. */
export function rateKey(item: Pick<RateCardItem, "format" | "label">) {
  return item.format === RateFormat.Custom
    ? `${RateFormat.Custom}:${item.label ?? ""}`
    : item.format;
}

export function rateLabel(item: Pick<RateCardItem, "format" | "label">) {
  if (item.format === RateFormat.Custom) return item.label ?? "";
  const info = rateFormatInfo(item.format);
  return info ? trans(info.labelKey) : item.format;
}

/**
 * The rate rows to show: every format of every connected platform plus the creator's own
 * formats, merged with what they already saved. New rows are offered when the creator said
 * they make that format. Every saved row is shown, also on a platform that is not connected
 * (its rates still price her deliverables) and a custom row no longer in her formats, so the
 * page can edit it and saving never drops a price she did not touch.
 */
export function buildRateRows(profile: CreatorProfile): RateCardItem[] {
  const saved = new Map(profile.rate_card.map((item) => [rateKey(item), item]));
  const connected = new Set(profile.social_accounts.map((account) => account.platform));
  const formats = new Set(profile.content_formats);

  const platformRows = RATE_FORMATS.filter((info) => connected.has(info.platform)).map(
    (info): RateCardItem =>
      saved.get(info.format) ?? {
        format: info.format,
        platform: info.platform,
        content_type: info.contentType,
        label: null,
        offered: info.fromFormats.some((format) => formats.has(format)),
        rate_amount: null,
        is_negotiable: true,
        usage_days: info.defaultUsageDays,
      },
  );

  const customRows = profile.custom_formats.map(
    (label): RateCardItem =>
      saved.get(rateKey({ format: RateFormat.Custom, label })) ?? {
        format: RateFormat.Custom,
        platform: null,
        content_type: ContentType.Other,
        label,
        offered: true,
        rate_amount: null,
        is_negotiable: true,
        usage_days: 30,
      },
  );

  const shown = new Set([...platformRows, ...customRows].map(rateKey));
  const otherSaved = profile.rate_card.filter((item) => !shown.has(rateKey(item)));

  return [...platformRows, ...customRows, ...otherSaved];
}

/** Platforms with saved rates but no connected account: shown greyed out, still priced. */
export function unconnectedRatePlatforms(profile: CreatorProfile): Set<Platform> {
  const connected = new Set(profile.social_accounts.map((account) => account.platform));
  return new Set(
    profile.rate_card
      .map((item) => item.platform)
      .filter((platform): platform is Platform => platform !== null && !connected.has(platform)),
  );
}

// Creator categories are the shared taxonomy (features/taxonomy). Stored values are taxonomy ids;
// older words ("food", "fitness") are shown as the term they now mean.
export const CATEGORIES: { value: string; label: string }[] = CATEGORY_OPTIONS.map((category) => ({
  value: category.value,
  label: category.label,
}));

export const categoryLabel = categoryName;

export const LANGUAGES: { code: string; labelKey: TranslationKey }[] = [
  { code: "en", labelKey: "creatorSetup.languages.en" },
  { code: "hi", labelKey: "creatorSetup.languages.hi" },
  { code: "mr", labelKey: "creatorSetup.languages.mr" },
  { code: "ta", labelKey: "creatorSetup.languages.ta" },
  { code: "te", labelKey: "creatorSetup.languages.te" },
  { code: "bn", labelKey: "creatorSetup.languages.bn" },
  { code: "gu", labelKey: "creatorSetup.languages.gu" },
  { code: "kn", labelKey: "creatorSetup.languages.kn" },
  { code: "ml", labelKey: "creatorSetup.languages.ml" },
  { code: "pa", labelKey: "creatorSetup.languages.pa" },
];

export function languageLabel(code: string) {
  const entry = LANGUAGES.find((language) => language.code === code);
  return entry ? trans(entry.labelKey) : code.toUpperCase();
}

export const COUNTRIES: { code: string; labelKey: TranslationKey }[] = [
  { code: "IN", labelKey: "creatorSetup.countries.IN" },
  { code: "AE", labelKey: "creatorSetup.countries.AE" },
  { code: "SG", labelKey: "creatorSetup.countries.SG" },
  { code: "GB", labelKey: "creatorSetup.countries.GB" },
  { code: "US", labelKey: "creatorSetup.countries.US" },
];

// Place names are data, not copy: they will come from a locations endpoint.
export const CITIES: Record<string, string[]> = {
  IN: [
    "Mumbai, Maharashtra",
    "Pune, Maharashtra",
    "Delhi",
    "Bengaluru, Karnataka",
    "Chennai, Tamil Nadu",
    "Hyderabad, Telangana",
    "Kolkata, West Bengal",
    "Ahmedabad, Gujarat",
    "Jaipur, Rajasthan",
    "Kochi, Kerala",
  ],
  AE: ["Dubai", "Abu Dhabi", "Sharjah"],
  SG: ["Singapore"],
  GB: ["London", "Manchester", "Birmingham"],
  US: ["New York, NY", "San Francisco, CA", "Austin, TX"],
};

export const GENDERS: { value: CreatorGender; labelKey: TranslationKey }[] = [
  { value: CreatorGender.Female, labelKey: "creatorSetup.gender.female" },
  { value: CreatorGender.Male, labelKey: "creatorSetup.gender.male" },
  { value: CreatorGender.NonBinary, labelKey: "creatorSetup.gender.nonBinary" },
  { value: CreatorGender.PreferNotToSay, labelKey: "creatorSetup.gender.preferNotToSay" },
];

export const TRAVEL_SCOPES: { value: TravelScope; labelKey: TranslationKey }[] = [
  { value: TravelScope.None, labelKey: "creatorSetup.travel.none" },
  { value: TravelScope.State, labelKey: "creatorSetup.travel.state" },
  { value: TravelScope.Country, labelKey: "creatorSetup.travel.country" },
  { value: TravelScope.Anywhere, labelKey: "creatorSetup.travel.anywhere" },
];

export const COLLABORATION_TYPES: {
  value: CollaborationType;
  labelKey: TranslationKey;
  hintKey: TranslationKey;
}[] = [
  {
    value: CollaborationType.Paid,
    labelKey: "creatorSetup.collaboration.paid.label",
    hintKey: "creatorSetup.collaboration.paid.hint",
  },
  {
    value: CollaborationType.Affiliate,
    labelKey: "creatorSetup.collaboration.affiliate.label",
    hintKey: "creatorSetup.collaboration.affiliate.hint",
  },
  {
    value: CollaborationType.Barter,
    labelKey: "creatorSetup.collaboration.barter.label",
    hintKey: "creatorSetup.collaboration.barter.hint",
  },
  {
    value: CollaborationType.Gifting,
    labelKey: "creatorSetup.collaboration.gifting.label",
    hintKey: "creatorSetup.collaboration.gifting.hint",
  },
];

export function collaborationLabel(value: CollaborationType) {
  const entry = COLLABORATION_TYPES.find((type) => type.value === value);
  return entry ? trans(entry.labelKey) : value;
}

export const USAGE_OPTIONS: { days: number; labelKey: TranslationKey }[] = [
  { days: 1, labelKey: "creatorSetup.usage.day" },
  { days: 7, labelKey: "creatorSetup.usage.week" },
  { days: 30, labelKey: "creatorSetup.usage.month" },
  { days: 90, labelKey: "creatorSetup.usage.quarter" },
  { days: 180, labelKey: "creatorSetup.usage.halfYear" },
  { days: 365, labelKey: "creatorSetup.usage.year" },
];

export const REPLY_OPTIONS = [2, 6, 12, 24, 48, 72];

/** Shown as one-tap additions under "Categories I won't work with". */
export const EXCLUSION_SUGGESTIONS: { value: string; labelKey: TranslationKey }[] = [
  { value: "alcohol", labelKey: "creatorSetup.exclusions.alcohol" },
  { value: "tobacco", labelKey: "creatorSetup.exclusions.tobacco" },
  { value: "gambling", labelKey: "creatorSetup.exclusions.gambling" },
  { value: "weight_loss_supplements", labelKey: "creatorSetup.exclusions.weightLoss" },
  { value: "sugary_drinks", labelKey: "creatorSetup.exclusions.sugaryDrinks" },
  { value: "fast_food", labelKey: "creatorSetup.exclusions.fastFood" },
  { value: "crypto", labelKey: "creatorSetup.exclusions.crypto" },
  { value: "fairness_creams", labelKey: "creatorSetup.exclusions.fairnessCreams" },
];

export function exclusionLabel(value: string) {
  const entry = EXCLUSION_SUGGESTIONS.find((suggestion) => suggestion.value === value);
  return entry ? trans(entry.labelKey) : value;
}
