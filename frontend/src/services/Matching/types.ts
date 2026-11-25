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

export interface RecommendationRow {
  campaign_id: string;
  creator_id: string;
  creator_name: string | null;
  rank: number | null;
  status: MatchStatus;
  brand_side_score: number;
  creator_side_score: number;
  reciprocal_score: number;
  gate: { state: "PASS" | "BELOW"; badge: string | null };
  price: {
    band: PriceBand | null;
    ask: number | null;
    overrun_inr: number | null;
    overrun_pct: number | null;
  };
  coverage: { brand?: number; creator?: number };
  reason: string;
  review_reasons: ReviewReason[];
  info: InfoNote[];
  verified: boolean;
  title?: string;
}

export interface RecommendationPage {
  campaign_id: string;
  status: StatusFilter;
  price_band: PriceBand | null;
  platform: MatchPlatform | null;
  total: number;
  totals: { eligible: number; review: number; excluded: number };
  limit: number;
  offset: number;
  items: RecommendationRow[];
  staleness: Staleness;
  run_id: string | null;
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
}
