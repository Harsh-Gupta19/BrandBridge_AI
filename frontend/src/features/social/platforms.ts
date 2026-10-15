import { trans, type TranslationKey } from "@/i18n";
import { Platform } from "@/services/Social/types";

// The platforms an account can be connected from, shared by creator and brand setup.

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
    nameKey: "social.platforms.instagram",
    optional: false,
    supportsPublicLookup: false,
    supportsOAuth: true,
    audienceKey: "social.audienceLabel.followers",
  },
  {
    platform: Platform.YouTube,
    nameKey: "social.platforms.youtube",
    optional: false,
    // A channel's full numbers need the owner's consent; a lookup only finds the channel.
    supportsPublicLookup: false,
    supportsOAuth: true,
    audienceKey: "social.audienceLabel.subscribers",
  },
  {
    platform: Platform.Bluesky,
    nameKey: "social.platforms.bluesky",
    optional: true,
    supportsPublicLookup: true,
    supportsOAuth: false,
    audienceKey: "social.audienceLabel.followers",
  },
  {
    platform: Platform.FACEBOOK,
    nameKey: "social.platforms.facebook",
    optional: true,
    supportsPublicLookup: true,
    supportsOAuth: false,
    audienceKey: "social.audienceLabel.followers",
  },
];

/** Brand setup (D01) offers Instagram, YouTube and Bluesky; brands don't connect Facebook. */
export const BRAND_PLATFORMS = PLATFORMS.filter((info) => info.platform !== Platform.FACEBOOK);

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
    platform === Platform.YouTube ? "social.audience.subscribers" : "social.audience.followers",
  )}`;
}
