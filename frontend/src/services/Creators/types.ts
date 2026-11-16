// Creator profile API contract, mirrored by backend/app/schemas/creator.py; keep both in step.
//
//   GET  /creators/me                  -> CreatorProfile (404 until a profile exists)
//   POST /creators                     -> CreatorProfile (first save; creates the profile)
//   PUT  /creators/{creatorId}         -> CreatorProfile (every later "Save and continue")
//   GET  /creators/{creatorId}/content -> ContentItemPage (posts read from the platforms)

/** Where a creator profile is in its life. */
export enum CreatorProfileStatus {
  NotStarted = "NOT_STARTED",
  Draft = "DRAFT",
  Published = "PUBLISHED",
}

/** Every screen of creator setup, in the order a creator walks them (A03 → B01…B09). */
export enum CreatorSetupStep {
  ConnectAccounts = "CONNECT_ACCOUNTS",
  FirstSync = "FIRST_SYNC",
  Basics = "BASICS",
  Content = "CONTENT",
  RatesAvailability = "RATES_AVAILABILITY",
  Values = "VALUES",
  Review = "REVIEW",
}

/** The four sections of the stepper and the completeness meter. */
export enum CreatorSetupSection {
  Connect = "CONNECT",
  Profile = "PROFILE",
  Rates = "RATES",
  Values = "VALUES",
}

export enum SectionStatus {
  NotStarted = "NOT_STARTED",
  InProgress = "IN_PROGRESS",
  Done = "DONE",
}

export enum Platform {
  Instagram = "INSTAGRAM",
  YouTube = "YOUTUBE",
  Bluesky = "BLUESKY",
  FACEBOOK = "FACEBOOK",
}

export enum SocialAccountStatus {
  /** Signed in through the platform; numbers are verified. */
  Verified = "VERIFIED",
  /** Looked up by handle; public numbers only. */
  Public = "PUBLIC",
  Syncing = "SYNCING",
  /** The platform connection ran out; the creator has to reconnect. */
  Expired = "EXPIRED",
  Failed = "FAILED",
  /**
   * Brand setup only: a brand's Instagram saved by handle with nothing read (no sign-in), shown
   * without a tick. Creators never get this status.
   */
  HandleOnly = "HANDLE_ONLY",
}

export enum DataProvenance {
  CreatorProvided = "CREATOR_PROVIDED",
  AuthorizedApi = "AUTHORIZED_API",
  PublicObservable = "PUBLIC_OBSERVABLE",
  AiDerived = "AI_DERIVED",
}

/** What a creator makes (B04 "Formats you deliver"). Custom formats are free text beside these. */
export enum ContentFormat {
  InstagramReel = "INSTAGRAM_REEL",
  InstagramStory = "INSTAGRAM_STORY",
  InstagramCarousel = "INSTAGRAM_CAROUSEL",
  InstagramStaticPost = "INSTAGRAM_STATIC_POST",
  YouTubeLongForm = "YOUTUBE_LONG_FORM",
  YouTubeShorts = "YOUTUBE_SHORTS",
  BlueskyPost = "BLUESKY_POST",
}

/**
 * What a creator puts a price on. Instagram static posts and stories share one price;
 * `Custom` rows price the creator's own formats and carry a `label`.
 */
export enum RateFormat {
  YouTubeLongForm = "YOUTUBE_LONG_FORM",
  YouTubeShorts = "YOUTUBE_SHORTS",
  YouTubeLive = "YOUTUBE_LIVE",
  InstagramReel = "INSTAGRAM_REEL",
  InstagramPostAndStory = "INSTAGRAM_POST_AND_STORY",
  InstagramCarousel = "INSTAGRAM_CAROUSEL",
  InstagramLive = "INSTAGRAM_LIVE",
  BlueskyPost = "BLUESKY_POST",
  Custom = "CUSTOM",
}

/** rate_card_items.content_type on the backend. */
export enum ContentType {
  Reel = "REEL",
  Story = "STORY",
  Post = "POST",
  Short = "SHORT",
  Video = "VIDEO",
  Carousel = "CAROUSEL",
  Other = "OTHER",
}

export enum CollaborationType {
  Paid = "PAID",
  Affiliate = "AFFILIATE",
  Barter = "BARTER",
  Gifting = "GIFTING",
}

export enum AvailabilityStatus {
  Available = "AVAILABLE",
  Unavailable = "UNAVAILABLE",
}

/** Optional self-description on the Basics step. Never inferred; blank until chosen. */
export enum CreatorGender {
  Male = "MALE",
  Female = "FEMALE",
  NonBinary = "NON_BINARY",
  PreferNotToSay = "PREFER_NOT_TO_SAY",
}

export enum TravelScope {
  None = "NONE",
  State = "STATE",
  Country = "COUNTRY",
  Anywhere = "ANYWHERE",
}

export enum ContentAnalysisStatus {
  Running = "RUNNING",
  Ready = "READY",
  Failed = "FAILED",
  /** No account connected, so there are no posts to read. */
  NotAvailable = "NOT_AVAILABLE",
}

export enum SuggestionDecision {
  Used = "USED",
  Ignored = "IGNORED",
}

/** Who last wrote a profile field: a connected platform, or the creator. */
export type FieldSource = Platform | "CREATOR";

export type ProfileField = "display_name" | "headline" | "bio" | "profile_image_url" | "city";

/** ISO date, `YYYY-MM-DD`. */
export type IsoDate = string;

export interface SectionCompleteness {
  section: CreatorSetupSection;
  status: SectionStatus;
  /** Share of the whole profile this section is worth, 0–1. */
  weight: number;
}

export interface Completeness {
  /** 0–1. Computed by the server, never sent by the client. */
  score: number;
  /** A profile can be published at or above this score (0.6). */
  publish_threshold: number;
  sections: SectionCompleteness[];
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
  /** Plain-language permissions the creator granted, e.g. "Read posts and stats". */
  permissions: string[];
  token_expires_at: string | null;
  last_synced_at: string | null;
  metrics: SocialMetrics | null;
  content_items_count: number;
}

export interface ContentShare {
  label: string;
  /** 0–1. */
  share: number;
}

export interface LanguageShare {
  code: string;
  share: number;
}

export interface DetectedFormat {
  format: ContentFormat;
  /** Posts of this format among the ones read. */
  seen: number;
}

export interface CategoryShare {
  category: string;
  share: number;
}

/** What we learned from the creator's recent posts (B04/B05). */
export interface ContentAnalysis {
  status: ContentAnalysisStatus;
  posts_read: number;
  posts_total: number;
  analysed_at: string | null;
  topics: ContentShare[];
  languages: LanguageShare[];
  detected_formats: DetectedFormat[];
  suggested_categories: string[];
  suggested_topics: string[];
  low_content_categories: CategoryShare[];
  decision: SuggestionDecision | null;
}

export interface CreatorPreferences {
  min_rate_inr: number | null;
  max_campaigns_month: number | null;
  responds_within_hours: number | null;
  collaboration_types: CollaborationType[];
  excluded_categories: string[];
  values_statement: string | null;
  /** "Take a break": no new offers while true. */
  is_paused: boolean;
}

export interface RateCardItem {
  format: RateFormat;
  platform: Platform | null;
  content_type: ContentType;
  /** Only for `RateFormat.Custom`: the creator's own name for the format. */
  label: string | null;
  offered: boolean;
  rate_amount: number | null;
  is_negotiable: boolean;
  usage_days: number | null;
}

export interface BundleItem {
  /** See `rateKey()`: the format, or `CUSTOM:<label>`. */
  rate_key: string;
  quantity: number;
}

export interface RateBundle {
  id: string;
  name: string;
  items: BundleItem[];
  price_inr: number;
  active: boolean;
}

export interface AvailabilityRange {
  start_date: IsoDate;
  end_date: IsoDate;
  status: AvailabilityStatus;
  notes: string | null;
}

export interface CreatorProfile {
  id: string;
  user_id: string;
  status: CreatorProfileStatus;
  /** The step the creator should resume at. */
  setup_step: CreatorSetupStep;
  completed_steps: CreatorSetupStep[];
  completeness: Completeness;

  display_name: string;
  headline: string | null;
  gender: CreatorGender | null;
  /** "Show on my card": brands see the gender only when this is on. */
  gender_visible: boolean;
  bio: string | null;
  profile_image_url: string | null;
  country_code: string | null;
  city: string | null;
  travel_scope: TravelScope;
  languages: string[];
  field_sources: Partial<Record<ProfileField, FieldSource>>;

  categories: string[];
  content_topics: string[];
  content_formats: ContentFormat[];
  custom_formats: string[];
  content_analysis: ContentAnalysis;

  preferences: CreatorPreferences;
  rate_card: RateCardItem[];
  bundles: RateBundle[];
  availability: AvailabilityRange[];
  social_accounts: SocialAccount[];

  is_discoverable: boolean;
  published_at: string | null;
  updated_at: string;
}

// ---- Writes ----------------------------------------------------------------

/** creator_profiles columns a client may send. Computed columns are deliberately absent. */
export interface CreatorProfileFields {
  display_name?: string;
  headline?: string | null;
  gender?: CreatorGender | null;
  gender_visible?: boolean;
  bio?: string | null;
  profile_image_url?: string | null;
  country_code?: string | null;
  city?: string | null;
  travel_scope?: TravelScope;
  languages?: string[];
  categories?: string[];
  content_topics?: string[];
  content_formats?: ContentFormat[];
  custom_formats?: string[];
  suggestion_decision?: SuggestionDecision | null;
  is_discoverable?: boolean;
}

/**
 * Attach a finished connection (see Integrations). The server saves the account, its numbers
 * and its posts from what it read itself — social_accounts, social_metric_snapshots and
 * creator_content_items — so the numbers on a profile can't be edited from the browser.
 */
export interface SocialAccountWrite {
  connection_id: string;
}

/**
 * Body of POST /creators and PUT /creators/{creatorId}. Each step sends only its own sections;
 * the server writes each section to its table(s) and recomputes completeness.
 */
export interface CreatorProfileWrite {
  /** The step being saved. The server records it as done and moves `setup_step` on. */
  setup_step: CreatorSetupStep;
  profile?: CreatorProfileFields;
  social_accounts?: SocialAccountWrite[];
  preferences?: Partial<CreatorPreferences>;
  rate_card?: { items: RateCardItem[]; bundles: RateBundle[] };
  availability?: AvailabilityRange[];
  /** Review & publish: make the profile visible to brands. */
  publish?: boolean;
}

// ---- Posts read from the platforms ---------------------------------------------

/** One creator_content_items row, with the engagement counts the platform reported. */
export interface ContentItem {
  id: string;
  platform: Platform | null;
  external_content_id: string | null;
  media_type: ContentType | null;
  caption: string | null;
  published_at: string | null;
  url: string | null;
  /** Null when the platform doesn't share the number (Bluesky has no views). */
  view_count: number | null;
  like_count: number | null;
  comment_count: number | null;
  share_count: number | null;
  organic_or_sponsored: string;
  data_provenance: DataProvenance;
}

export interface ContentItemPage {
  items: ContentItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ContentItemQuery {
  platform?: Platform;
  limit?: number;
  offset?: number;
}

/** E04: a creator as a brand sees them (mirrors CreatorPublicOut). */
export interface CreatorPublicView {
  id: string;
  display_name: string;
  headline: string | null;
  bio: string | null;
  profile_image_url: string | null;
  gender: CreatorGender | null;
  country_code: string | null;
  city: string | null;
  travel_scope: TravelScope;
  languages: string[];
  categories: string[];
  content_topics: string[];
  content_formats: ContentFormat[];
  completeness_score: number;
  is_discoverable: boolean;
  published_at: string | null;
  values_statement: string | null;
  collaboration_types: CollaborationType[];
  responds_within_hours: number | null;
  social_accounts: SocialAccount[];
  rate_card: RateCardItem[];
  bundles: RateBundle[];
  availability: AvailabilityRange[];
  collaborations: { active: number; completed: number };
  recent_content: ContentItem[];
  clusters: { label: string; share: number; item_count: number | null }[];
  max_campaigns_month: number | null;
  match: {
    campaign_id: string;
    match_score_id: string;
    rank: number | null;
    reciprocal: number | null;
    brand_side: number | null;
    creator_side: number | null;
    semantic: number | null;
    eligibility_status: string;
  } | null;
  is_me: boolean;
}
