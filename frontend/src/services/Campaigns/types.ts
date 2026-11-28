// Campaign API contract (D06–D09), from the V6 data map: campaigns, campaign_requirements,
// campaign_discovery_policy, campaign_competitor_policies and competitor_registry.
//
//   GET  /campaigns?brand=me&status=   -> CampaignSummary[] (D06)
//   POST /campaigns                    -> Campaign (D07: a DRAFT with raw_brief stored verbatim)
//   GET  /campaigns/{campaignId}        -> Campaign
//   PUT  /campaigns/{campaignId}        -> Campaign (every later "Save and continue")
//   GET  /competitors?q=                -> CompetitorEntry[] (shared registry, D08)
//
// Like brand setup, each step sends only its own part with the step it saves. Nothing reaches a
// creator until a person confirms the brief (D08) and publishes (D09).

import type { Platform } from "@/services/Creators/types";

/** campaigns.status. */
export enum CampaignStatus {
  Draft = "DRAFT",
  /** The brief was read; waiting for the brand to check it (D08). */
  Parsed = "PARSED",
  /** Confirmed by a person; the shortlist can be shaped (D09). */
  Ready = "READY",
  Published = "PUBLISHED",
  Paused = "PAUSED",
  Closed = "CLOSED",
  Archived = "ARCHIVED",
}

/** The three screens of a new campaign. */
export enum CampaignStep {
  Describe = "DESCRIBE",
  CheckBrief = "CHECK_BRIEF",
  Shortlist = "SHORTLIST",
}

/** The deliverables a brand can tick on D07 (campaigns.content_formats). */
export enum Deliverable {
  InstagramReel = "INSTAGRAM_REEL",
  InstagramStory = "INSTAGRAM_STORY",
  InstagramPost = "INSTAGRAM_POST",
  InstagramCarousel = "INSTAGRAM_CAROUSEL",
  /** A long-form YouTube video. */
  YouTubeVideo = "YOUTUBE_VIDEO",
  YouTubeShort = "YOUTUBE_SHORT",
  YouTubeLive = "YOUTUBE_LIVE",
  BlueskyPost = "BLUESKY_POST",
}

/** campaigns.objective. */
export enum CampaignObjective {
  Awareness = "AWARENESS",
  Launch = "LAUNCH",
  Sales = "SALES",
  Content = "CONTENT",
}

/** campaign_discovery_policy.mode — the D09 preset. Weights are kept in code. */
export enum DiscoveryMode {
  Conventional = "CONVENTIONAL",
  Adjacent = "ADJACENT",
  FreshToVertical = "FRESH_TO_VERTICAL",
  NoPreference = "NO_PREFERENCE",
}

/** campaign_competitor_policies.association_type. */
export enum CompetitorAssociation {
  PaidPartnership = "PAID_PARTNERSHIP",
  AnyMention = "ANY_MENTION",
}

/** campaign_competitor_policies.action. */
export enum CompetitorAction {
  Exclude = "EXCLUDE",
  Flag = "FLAG",
}

/** A field read from the brief (D08), with the words it came from. */
export type ExtractedField =
  | "objective"
  | "budget"
  | "dates"
  | "deliverables"
  | "platforms"
  | "geographies"
  | "audience_age"
  | "languages"
  | "min_followers"
  | "max_rate"
  | "categories"
  | "rules"
  | "exclusivity"
  | "competitors";

export interface Extraction {
  field: ExtractedField;
  /** 0–1. ≥ 0.85 shows "Sure", below shows "Please check". */
  confidence: number;
  /** The words in the brief this came from; `null` when it is a default. */
  source_span: string | null;
}

/** campaign_requirements: the typed, confirmed reading of the brief. */
export interface CampaignRequirements {
  category: string | null;
  target_age_min: number | null;
  target_age_max: number | null;
  geographies: string[];
  languages: string[];
  platforms: Platform[];
  content_types: Deliverable[];
  min_followers: number | null;
  /** The most the brand pays one creator; a must-have. */
  max_rate_inr: number | null;
  /** campaign_requirements.preferred_categories — creator categories ranked higher (not a filter). */
  preferred_categories: string[];
  /** campaign_requirements.mandatory_constraints — rules creators must follow ("no miracle claims"). */
  mandatory_constraints: string[];
  /** Exclusivity asked for in the brief: days, and against whom. Not in V6 (see docs §12). */
  exclusivity_days: number | null;
  exclusivity_scope: string | null;
  physical_attendance: boolean;
  attendance_city: string | null;
  /** The deal on offer (0018). The page sends back what it was shown until D08 edits it. */
  collaboration_model?: "PAID" | "AFFILIATE" | "BARTER" | "GIFTING" | null;
  /** What each creator delivers, with counts; `content_types` is its distinct types. */
  deliverables?: { content_type: Deliverable; count: number }[];
  /** True: no budget stretch; the limit is `max_rate_inr`. */
  strict_budget?: boolean;
  confirmed_at: string | null;
}

export interface DiscoveryPolicy {
  mode: DiscoveryMode;
  enable_fairness_rerank: boolean;
  /** Read-only: derived from the mode on the server (novelty_weight, diversity_lambda). */
  novelty_weight: number;
  diversity_lambda: number;
}

/** competitor_registry. */
export interface CompetitorEntry {
  id: string;
  parent_entity: string;
  brand: string;
  product_line: string | null;
  aliases: string[];
}

/** campaign_competitor_policies, with the registry entry it points at. */
export interface CompetitorPolicy {
  competitor: CompetitorEntry;
  association_type: CompetitorAssociation;
  lookback_days: number;
  action: CompetitorAction;
}

/** A category word in the brief and the taxonomy term it was read as. */
export interface CategoryReading {
  words: string[];
  /** Taxonomy category or subcategory id. */
  term_id: string;
  name: string;
  subject_tags: string[];
}

export interface DeliverableCount {
  content_type: Deliverable;
  count: number;
}

export interface IntentReading {
  wanted: { id: string; name: string; share: number }[];
  words_found: Record<string, string[]>;
}

export interface Campaign {
  id: string;
  brand_profile_id: string;
  status: CampaignStatus;
  /** The screen to resume at. */
  step: CampaignStep;

  title: string;
  product_id: string | null;
  raw_brief: string;
  objective: CampaignObjective | null;
  budget_min: number | null;
  budget_max: number | null;
  currency: string;
  starts_on: string | null;
  ends_on: string | null;
  preferred_platforms: Platform[];
  content_formats: Deliverable[];

  requirements: CampaignRequirements;
  extraction: Extraction[];
  /** What the brief's category words were read as: “millet snacks” → Food & cooking. */
  category_readings?: CategoryReading[];
  /** Deliverable counts named in the brief ("3 Reels and 2 stories"), for the brand to confirm. */
  deliverable_suggestions?: DeliverableCount[];
  /** The deal type the brief points at ("discount code" → AFFILIATE), for the brand to confirm. */
  collaboration_model_suggestion?: { value: string; source_span: string | null } | null;
  /** The intents matching reads the campaign as wanting (objective + brief words). */
  intent_reading?: IntentReading | null;
  parser_version: string | null;
  parsed_at: string | null;
  confirmed_at: string | null;

  /**
   * Creators can find this campaign on their own (campaign search, "campaigns for you").
   * Off: only creators the brand invites see it. Defaults to true.
   */
  is_discoverable: boolean;

  discovery_policy: DiscoveryPolicy | null;
  competitor_policies: CompetitorPolicy[];
  /** "Discovery running" on D09 / D06 while the ranked list is being built. */
  discovery_running: boolean;
  published_at: string | null;
  updated_at: string;
}

/** One row of D06. */
export interface CampaignSummary {
  id: string;
  title: string;
  product_name: string | null;
  product_id: string | null;
  status: CampaignStatus;
  step: CampaignStep;
  starts_on: string | null;
  ends_on: string | null;
  budget_max: number | null;
  matched: number;
  invited: number;
  signed: number;
  committed_spend_inr: number;
  discovery_running: boolean;
  updated_at: string;
}

// ---- Writes -----------------------------------------------------------------------

export interface CampaignDescribe {
  title: string;
  product_id: string | null;
  raw_brief: string;
  preferred_platforms: Platform[];
  content_formats: Deliverable[];
  /** The bundle each creator delivers, with counts ("1 Reel + 2 Stories"). When sent, its
   * types are the content formats and D08 starts from these counts. */
  deliverables?: DeliverableCount[];
}

export interface CampaignCheck {
  title: string;
  objective: CampaignObjective | null;
  budget_min: number | null;
  budget_max: number | null;
  starts_on: string | null;
  ends_on: string | null;
  requirements: Omit<CampaignRequirements, "confirmed_at">;
  is_discoverable: boolean;
}

export interface CompetitorPolicyWrite {
  competitor_id: string;
  association_type: CompetitorAssociation;
  lookback_days: number;
  action: CompetitorAction;
}

/**
 * Body of POST /campaigns and PUT /campaigns/{id}.
 * - DESCRIBE: `describe`; `read_brief: true` runs extraction (DRAFT → PARSED), false saves a draft.
 * - CHECK_BRIEF: `check` and `competitors`; the person confirms (PARSED → READY, confirmed_at).
 * - SHORTLIST: `discovery`; `publish: true` starts discovery (→ PUBLISHED).
 */
export interface CampaignWrite {
  step: CampaignStep;
  describe?: CampaignDescribe;
  read_brief?: boolean;
  check?: CampaignCheck;
  discovery?: { mode: DiscoveryMode; enable_fairness_rerank: boolean };
  competitors?: CompetitorPolicyWrite[];
  publish?: boolean;
}
