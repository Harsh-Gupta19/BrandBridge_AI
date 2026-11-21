// Mirrors backend/app/schemas/recommendation.py (discovery stage 6 and Direction B).

export interface Pipeline {
  eligible: number;
  excluded: number;
  review_required: number;
  retrieved: number;
  scored: number;
  returned: number;
  rule_version: string;
  feature_version: string;
  model_version: string;
  representation_version: string | null;
  campaign_representation_version: string | null;
  text_source: string | null;
  scoring_profile: string;
  reciprocal_method: string;
  rerank_applied: boolean;
  latency_ms: number;
}

export interface CreatorCard {
  id: string;
  display_name: string;
  headline: string | null;
  city: string | null;
  categories: string[];
  followers: number | null;
  platforms: string[];
  languages: string[];
  verified: boolean;
  as_of: string | null;
  /** The cheapest matching rate the score read. */
  quote: number | null;
  /** Card total for all the campaign's deliverables; null when one has no rate on the card. */
  bundle_total?: number | null;
}

export interface Scores {
  structured: number | null;
  semantic: number | null;
  brand_side: number | null;
  creator_side: number | null;
  reciprocal: number | null;
  reranked: number | null;
}

export interface Evidence {
  kind: string;
  label: string;
  value_text: string | null;
  value_numeric: number | null;
}

export interface RecommendationItem {
  rank: number | null;
  match_score_id: string;
  creator: CreatorCard;
  eligibility_status: string;
  pool: string;
  scores: Scores;
  components: Record<string, number | string | boolean>;
  evidence: Evidence[];
}

export interface Recommendations {
  campaign_id: string;
  generated_at: string | null;
  pipeline: Pipeline;
  items: RecommendationItem[];
}

export interface ExclusionItem {
  creator_id: string;
  display_name: string;
  city: string | null;
  languages: string[];
  followers: number | null;
  rule_code: string;
  rule_version: string;
  detail: string | null;
  confidence: number | null;
  review: boolean;
}

export interface Exclusions {
  campaign_id: string;
  excluded: number;
  review: number;
  in_reach: number;
  ranked: number;
  counts: Record<string, number>;
  items: ExclusionItem[];
}

export interface CampaignCard {
  id: string;
  title: string;
  brand_name: string;
  objective: string | null;
  budget_max: number | null;
  max_rate_inr: number | null;
  platforms: string[];
  content_types: string[];
  starts_on: string | null;
  ends_on: string | null;
  text_source: string | null;
}

export interface OpportunityItem {
  rank: number | null;
  match_score_id: string;
  campaign: CampaignCard;
  eligibility_status: string;
  scores: Scores;
  components: Record<string, number | string | boolean>;
  why: string[];
}

export interface Opportunities {
  creator_id: string;
  generated_at: string | null;
  pipeline: {
    published: number;
    blocked: number;
    gated: number;
    returned: number;
    rule_version: string;
    feature_version: string;
    model_version: string;
    creator_side_gate: number;
    latency_ms: number;
  };
  items: OpportunityItem[];
}

export interface Explanation {
  match_score_id: string;
  audience: "BRAND" | "CREATOR";
  text: string;
  status: "GENERATED" | "FALLBACK";
  provider: string | null;
  model: string | null;
  prompt_version: string;
  checked_numbers: number;
  unsupported_numbers: number[];
  created_at: string;
  facts: Record<string, unknown>;
}

export interface KnowledgeAnswer {
  question: string;
  status: "ANSWER" | "FALLBACK" | "REFUSED";
  text: string;
  sources: {
    n: number;
    document_id: string;
    filename: string;
    page: number | null;
    similarity: number;
  }[];
  best_similarity: number | null;
  provider: string | null;
  model: string | null;
  prompt_version: string;
}

export interface WorkflowRun {
  run_id: string;
  status: "RUNNING" | "AWAITING_APPROVAL" | "DRAFTED" | "REJECTED" | "FAILED";
  campaign_id: string;
  shortlist: Record<string, unknown>[];
  explanations: Record<string, string>;
  guidelines: { filename: string; page: number | null; text: string; similarity: number }[];
  drafts: Record<string, string>;
  errors: string[];
  state_version: string;
  feature_version: string;
  model_version: string;
}

/** E05: the invite screen's rows (mirrors InviteDraftsOut). */
export interface InviteDraftItem {
  creator_id: string;
  display_name: string;
  rank: number | null;
  match_score_id: string | null;
  reciprocal: number | null;
  quote: number | null;
  deliverables: string[];
  draft: string;
  draft_source: "AI" | "TEMPLATE" | "WORKFLOW";
  open_proposal: boolean;
}

export interface InviteDrafts {
  campaign_id: string;
  title: string;
  max_rate_inr: number | null;
  budget_max: number | null;
  content_types: string[];
  starts_on: string | null;
  ends_on: string | null;
  items: InviteDraftItem[];
}

/** B11: published campaigns my own hard rules left out, by the first rule that failed. */
export interface LeftOut {
  published: number;
  eligible: number;
  paused: boolean;
  by_rule: Record<string, number>;
  unreadable: number;
}

/** B16 / B15: the brand behind a campaign as the creator sees it (mirrors BrandViewOut). */
export interface BrandView {
  brand_id: string;
  brand_name: string;
  industry: string | null;
  city: string | null;
  description: string | null;
  website_url: string | null;
  website_verified: boolean;
  logo_uri: string | null;
  since_year: number | null;
  payment_terms_days: number | null;
  accounts: {
    platform: string;
    handle: string | null;
    profile_url: string | null;
    verified: boolean;
    followers: number | null;
  }[];
  products: { id: string; name: string; category: string | null; price_inr: number | null }[];
  campaigns: {
    id: string;
    title: string;
    product_name: string | null;
    starts_on: string | null;
    ends_on: string | null;
    max_rate_inr: number | null;
    content_types: string[];
    eligibility_status: string | null;
    reciprocal: number | null;
    excluded_rule: string | null;
  }[];
  track_record: {
    completed: number;
    paid: number;
    pays_within_days: number | null;
    rating: number | null;
    rated_by: number;
    reply_hours: number | null;
  };
  wall: {
    followers: number;
    posts: number;
    following: boolean;
    recent: {
      id: string;
      post_kind: string;
      body: string;
      created_at: string;
      reply_count: number;
      reaction_count: number;
    }[];
  };
  documents: {
    id: string;
    filename: string;
    page_count: number | null;
    sections: number;
    ingest_status: string;
    created_at: string;
  }[];
  ask_campaign_id: string | null;
}
