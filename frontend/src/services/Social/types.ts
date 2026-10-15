// Social accounts shared by creator and brand profiles. One social_accounts table holds both:
// `profile_kind` says whether `profile_id` is a creator_profiles or a brand_profiles row.

export enum Platform {
  Instagram = "INSTAGRAM",
  YouTube = "YOUTUBE",
  Bluesky = "BLUESKY",
  FACEBOOK = "FACEBOOK",
}

/** Which profile a social account (or a connection) belongs to. social_accounts.profile_kind. */
export enum ProfileKind {
  Creator = "CREATOR",
  Brand = "BRAND",
}

export enum SocialAccountStatus {
  /** Signed in through the platform; numbers are verified. */
  Verified = "VERIFIED",
  /** Looked up by handle; public numbers only. */
  Public = "PUBLIC",
  /** Saved by handle with nothing read (a brand's Instagram without sign-in); shown without a tick. */
  HandleOnly = "HANDLE_ONLY",
  Syncing = "SYNCING",
  /** The platform connection ran out; the owner has to reconnect. */
  Expired = "EXPIRED",
  Failed = "FAILED",
}

export enum DataProvenance {
  CreatorProvided = "CREATOR_PROVIDED",
  AuthorizedApi = "AUTHORIZED_API",
  PublicObservable = "PUBLIC_OBSERVABLE",
  AiDerived = "AI_DERIVED",
}

export interface SocialMetrics {
  followers: number | null;
  median_views: number | null;
  average_views: number | null;
  average_likes: number | null;
  average_comments: number | null;
  /** 0–1. */
  engagement_rate: number | null;
  posts_last_30_days: number | null;
  /** How many recent posts the numbers were read from. */
  sample_size: number | null;
  total_content: number | null;
  captured_at: string;
}

export interface SocialAccount {
  id: string;
  platform: Platform;
  handle: string;
  display_name: string | null;
  profile_url: string | null;
  account_type: string | null;
  status: SocialAccountStatus;
  verified_by_oauth: boolean;
  data_provenance: DataProvenance;
  /** Plain-language permissions granted, e.g. "Read posts and stats". */
  permissions: string[];
  token_expires_at: string | null;
  last_synced_at: string | null;
  metrics: SocialMetrics | null;
  /** Posts read from the account. Always 0 for brand accounts (no content sync). */
  content_items_count: number;
}
