// Matching v3.1 API shapes (backend/app/schemas/discovery.py and matching.py). The screens show
// these values as they are: nothing is scored or recomputed in the browser.

export type MatchStatus = "eligible" | "review";
export type StatusFilter = MatchStatus | "all";
export type PriceBand =
  | "WITHIN_BUDGET"
  | "ABOVE_BUDGET"
  | "OVER_LIMIT"
  | "PRICE_UNKNOWN"
  | "NO_BUDGET";
export type MatchPlatform = "INSTAGRAM" | "YOUTUBE" | "BLUESKY";

export interface Staleness {
  stale: boolean;
  /** not_generated | requirements | creator_profile | creator_preferences | rates | … | config */
  reasons: string[];
  computed_at: string | null;
}

export interface ReviewReason {
  rule: string;
  detail: string | null;
}

/** components.info: shown as information, never as a flag. */
export interface InfoNote {
  rule: string;
  type: "info";
  text: string;
  detail?: string | null;
}

export interface DeliverableLine {
  content_type: string;
  count: number;
}

export interface CreatorSnapshot {
  city: string | null;
  languages: string[];
  platforms: string[];
  followers: number | null;
  /** 0–1 */
  engagement_rate: number | null;
  as_of: string | null;
}

export interface CampaignSummary {
  id: string;
  title: string;
  status: string;
  deliverables: DeliverableLine[];
  budget_min: number | null;
  budget_max: number | null;
  confirmed_at: string | null;
}

export interface RecommendationRow {
  campaign_id: string;
  creator_id: string;
  creator_name: string | null;
  /** The pair's rank in the full run (kept for reference). */
  rank: number | null;
  /** 1, 2, 3… among the listed creators of this filter (E01). */
  position?: number | null;
  status: MatchStatus;
  brand_side_score: number;
  creator_side_score: number;
  reciprocal_score: number;
  gate: { state: "PASS" | "BELOW"; badge: string | null };
  price: {
    band: PriceBand | null;
    ask: number | null;
    /** The campaign's budget per creator and the suggested stretch limit. */
    budget?: number | null;
    limit?: number | null;
    overrun_inr: number | null;
    overrun_pct: number | null;
  };
  coverage: { brand?: number; creator?: number };
  reason: string;
  review_reasons: ReviewReason[];
  info: InfoNote[];
  verified: boolean;
  title?: string;
  /** Public facts for the evidence line (E01). */
  creator?: CreatorSnapshot | null;
  /** B11 card fields (Opportunities sections only). */
  brand_id?: string;
  brand_name?: string | null;
  starts_on?: string | null;
  ends_on?: string | null;
  brief_excerpt?: string;
  deliverables?: DeliverableLine[];
  languages?: string[];
  budget_per_creator?: number | null;
}

export interface RecommendationPage {
  campaign_id: string;
  status: StatusFilter;
  price_band: PriceBand | null;
  platform: MatchPlatform | null;
  total: number;
  totals: { eligible: number; review: number; excluded: number };
  /** Rows stored for the list; review is 0 when only the top eligible creators are stored. */
  listed?: { eligible: number; review: number };
  limit: number;
  offset: number;
  items: RecommendationRow[];
  staleness: Staleness;
  run_id: string | null;
  campaign?: CampaignSummary | null;
}

export interface GenerateResult {
  campaign_id: string;
  run_id: string;
  counts: {
    candidates: number;
    eligible: number;
    review: number;
    excluded: number;
    excluded_by_rule: Record<string, number>;
    review_by_rule: Record<string, number>;
  };
  first_page: RecommendationPage | null;
}

export interface ExclusionRow {
  creator_id: string;
  creator_name: string | null;
  rule: string;
  outcome: "FAIL" | "REVIEW";
  detail: string | null;
}

export interface RecoverySuggestion {
  rule: string;
  change: string;
  recovered_in_top: number;
  top_n: number;
  creators_excluded_only_by_rule: number;
}

export interface SuggestionsOut {
  campaign_id: string;
  suggestions: RecoverySuggestion[];
}

export interface ExclusionPage {
  campaign_id: string;
  counts: Record<string, { FAIL?: number; REVIEW?: number }>;
  total: number;
  limit: number;
  offset: number;
  items: ExclusionRow[];
  suggestion: RecoverySuggestion | null;
  suggestions: RecoverySuggestion[];
}

export interface Feature {
  name: string;
  raw: number | string | null;
  value: number;
  weight: number;
  contribution: number;
  confidence: number;
  evidence_ids: string[];
  note: string | null;
}

export interface IntentBlock {
  used: boolean;
  wanted: Record<string, number>;
  words_found: Record<string, string[]>;
  creator_shares: Record<string, number> | null;
  creator_posts: number | null;
  intent_fit: number | null;
  confidence: number;
  value: number | null;
  note: string | null;
}

export interface Components {
  versions: Record<string, unknown>;
  brand: Feature[];
  creator: Feature[];
  coverage: { brand?: number; creator?: number } | null;
  gate: { threshold: number; state: "PASS" | "BELOW"; discover: string | null } | null;
  price: {
    band: PriceBand;
    ask: number | null;
    budget?: number | null;
    limit?: number | null;
    overrun_inr?: number | null;
    overrun_pct?: number | null;
    strict?: boolean;
  } | null;
  rules: Record<"PASS" | "REVIEW" | "FAIL" | "SKIPPED", string[]>;
  content: {
    used: boolean;
    reason: string;
    intent?: IntentBlock;
    best_cluster?: string | null;
    exemplar_item_ids?: string[];
  };
  info: InfoNote[];
}

export interface Evidence {
  id: string;
  kind: string;
  label: string;
  value_text: string | null;
  value_numeric: number | null;
  /** oauth | public | creator */
  source: string | null;
  source_table: string | null;
}

export interface Neighbour {
  rank: number | null;
  campaign_id: string;
  creator_id: string;
  reciprocal_score: number | null;
  deltas: Record<string, number>;
}

/** A line between the itemised deliverables and the creator's card total, so the table adds up:
 * her cheaper covering bundle (negative) or the top-up to her minimum (positive). When
 * `covers_lines`, the bundle also prices deliverables that have no rate of their own. */
export interface CardAdjustment {
  kind: "BUNDLE" | "MINIMUM";
  label: string | null;
  amount: number;
  covers_lines: boolean;
}

export interface MatchTerms {
  campaign_title: string;
  brand_id: string;
  brand_name: string | null;
  collaboration_model: string | null;
  deliverables: { content_type: string; count: number }[];
  content_types: string[];
  starts_on: string | null;
  ends_on: string | null;
  payment_terms_days: number | null;
  /** False: the brand has no public page yet (B16), so B12 shows its name without a link. */
  brand_page_published?: boolean;
  brief?: string | null;
  brand_city?: string | null;
  languages?: string[];
  rules?: string[];
  budget_per_creator?: number | null;
  price_lines?: { content_type: string; count: number; rate: number | null; total: number | null }[];
  /** Her card for the deliverables (lines + price_adjustments), as C01 / C02 / E05 show it. */
  card_total?: number | null;
  price_adjustments?: CardAdjustment[];
}

export interface MatchDetail {
  view: "brand" | "creator";
  campaign_id: string;
  creator_id: string;
  rank: number | null;
  status: MatchStatus;
  brand_side_score: number | null;
  creator_side_score: number;
  reciprocal_score: number;
  components: Components;
  evidence: Evidence[];
  review_reasons: ReviewReason[];
  content: Components["content"] | "not_used_yet";
  neighbours: Neighbour[];
  verified: boolean;
  computed_at: string | null;
  creator_name: string | null;
  terms: MatchTerms | null;
}

export interface ShortlistCheck {
  campaign_id: string;
  band: PriceBand;
  total_ask: number | null;
  budget: number | null;
  limit: number | null;
  overrun_inr: number | null;
  overrun_pct: number | null;
  strict: boolean;
  unknown_creator_ids: string[];
  note: string;
}

export interface OpportunitySection extends RecommendationRow {
  title: string;
}

export interface OpportunitiesV2 {
  creator_name: string;
  total: number;
  /** Live campaigns looked at, and those that left the creator out (with reasons). */
  candidates_evaluated?: number;
  excluded?: { campaign_id: string; title: string; reasons: string[] }[];
  recommended: OpportunitySection[];
  worth_a_look: OpportunitySection[];
  not_shown: Record<string, number>;
  staleness: Staleness | null;
}

export interface RefreshResult {
  creator_id: string;
  run_id: string;
  campaigns: number;
  scored: number;
  excluded: number;
}

export interface BrandPublic {
  id: string;
  brand_name: string;
  industry: string | null;
  vertical: string | null;
  vertical_name: string | null;
  description: string | null;
  website_url: string | null;
  logo_uri: string | null;
  city: string | null;
  country_code: string;
  live_campaigns: number;
  open_campaigns?: BrandCampaign[];
  /** The signed-in creator's own profile id (links to B12). */
  viewer_creator_id?: string | null;
  products?: { name: string; price_inr: number | null }[];
  accounts?: { platform: string; handle: string | null; verified: boolean; followers: number | null }[];
}

export interface BrandCampaign {
  id: string;
  title: string;
  product: string | null;
  starts_on: string | null;
  ends_on: string | null;
  deliverables: DeliverableLine[];
  budget_per_creator: number | null;
  /** The signed-in creator's stored match (Sr), when there is one. */
  your_match: number | null;
  /** Rule codes that left the creator out. */
  not_eligible: string[];
}

/** E04: a creator as the campaign's brand sees them (public facts only). */
export interface CreatorBrandView {
  creator_id: string;
  campaign_id: string;
  campaign_title: string;
  display_name: string;
  headline: string | null;
  city: string | null;
  languages: string[];
  categories: string[];
  content_topics: string[];
  content_formats: string[];
  verified: boolean;
  accounts: {
    platform: string;
    handle: string | null;
    verified: boolean;
    followers: number | null;
    median_views: number | null;
    engagement_rate: number | null;
    posts_sampled: number | null;
    as_of: string | null;
  }[];
  rates: { platform: string; content_type: string; label: string | null; amount: number; negotiable: boolean }[];
  deliverables: DeliverableLine[];
  price: RecommendationRow["price"];
  starts_on: string | null;
  ends_on: string | null;
  blocked: { starts_on: string; ends_on: string; status: string }[];
  max_campaigns_month: number | null;
  responds_within_hours: number | null;
  content_restrictions: string[];
  values_statement: string | null;
  recent_posts: {
    published_at: string | null;
    media_type: string | null;
    caption: string;
    views: number | null;
    likes: number | null;
    sponsored: boolean;
    brand: string | null;
  }[];
  rank: number | null;
  status: MatchStatus | null;
  reciprocal_score: number | null;
  review_reasons: ReviewReason[];
  excluded_by: string[];
}

// ---- Search ranked by the two-way match (v10 A04-A05c; backend/app/schemas/ranked_search.py) ----

export type SearchSort = "match" | "relevance";

/** Why an entry matched the words. */
export interface SearchReason {
  matched_by: "meaning" | "words" | "both" | "brand" | "name";
  semantic_similarity: number | null;
  lexical_score: number | null;
  exact_name: boolean;
  snippet: string | null;
  /** 1, 2, 3... in the words' order ("Most relevant"). */
  relevance: number;
}

/** A05b / A04b: an E01 row plus why the creator matched the words. */
export interface CreatorSearchRow extends RecommendationRow {
  search: SearchReason;
}

export interface CreatorSearchPage {
  campaign: CampaignSummary | null;
  query: string;
  sort: SearchSort;
  matched: number;
  passed: number;
  left_out: number;
  left_out_by_rule: Record<string, number>;
  total: number;
  limit: number;
  offset: number;
  items: CreatorSearchRow[];
  /** Named by the words but left out by a must-have: listed by name with the rules. */
  named_left_out?: NamedLeftOutRow[];
}

/** A creator the brand searched for by name who does not meet the campaign's must-haves. */
export interface NamedLeftOutRow {
  creator_id: string;
  creator_name: string | null;
  name_match: "exact" | "partial";
  reasons: { rule: string; detail: string | null }[];
  search: SearchReason;
}

export interface CreatorSearchQuery {
  q: string;
  sort?: SearchSort;
  platform?: MatchPlatform | null;
  verified_only?: boolean;
  hide_flagged?: boolean;
  limit?: number;
  offset?: number;
}

export interface BrandSearchHit {
  id: string;
  brand_name: string;
  industry: string | null;
  city: string | null;
  open_campaigns: number;
  name_match: "exact" | "partial" | null;
  search: SearchReason;
  collaborations_in_progress: number;
  collaboration_id: string | null;
  collaboration_campaign: string | null;
}

/** A05 / A05c: a B11 card plus why it matched and whether she already works on it. */
export interface CampaignSearchCard extends OpportunitySection {
  search: SearchReason;
  in_collaboration: boolean;
  collaboration_id: string | null;
}

export interface CampaignSearchPage {
  query: string;
  sort: SearchSort;
  platform: string | null;
  brands: BrandSearchHit[];
  matched: number;
  total: number;
  limit: number;
  offset: number;
  campaigns: CampaignSearchCard[];
  /** Matched campaigns her own limits left out: counts only, never names. */
  not_open: number;
  not_open_by_rule: Record<string, number>;
}

export interface CampaignSearchQuery {
  q: string;
  sort?: SearchSort;
  platform?: MatchPlatform | null;
  limit?: number;
  offset?: number;
}
