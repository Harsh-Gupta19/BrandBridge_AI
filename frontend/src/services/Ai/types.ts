// LangChain chain API shapes (backend/app/schemas/ai.py). `source` says who wrote the text: "ai"
// (the model, checked on the server) or "template" (plain code, when the model is off or its text
// failed a check). `run_id` is the logged AI call (GET /ai/runs/{id}).

export type TextSource = "ai" | "template";

export interface MatchExplanation {
  summary: string;
  strengths: string[];
  watch_outs: string[];
  source: TextSource;
  /** Why the template was used, in plain words; null when the model wrote it. */
  note: string | null;
  prompt_version: string;
  /** True when the stored text for this match was shown (the same match gets the same text). */
  cache_hit: boolean;
  run_id: string | null;
}

export interface ProposalDraft {
  /** "brand": an invitation to the creator; "creator": a proposal to the brand. */
  sender: "brand" | "creator";
  subject: string;
  message: string;
  source: TextSource;
  note: string | null;
  prompt_version: string;
  /** Brand documents the draft drew on, e.g. "Brand guidelines, p. 4". */
  guideline_sources: string[];
  /** Always false: the draft is never saved or sent by the AI. */
  sent: false;
  run_id: string | null;
}

/** The D08 fields the brief parser can suggest (the form's own field names). */
export type BriefField =
  | "objective"
  | "budget_min"
  | "budget_max"
  | "starts_on"
  | "ends_on"
  | "platforms"
  | "content_types"
  | "geographies"
  | "languages"
  | "target_age_min"
  | "target_age_max"
  | "min_followers"
  | "max_rate_inr"
  | "preferred_categories"
  | "mandatory_constraints"
  | "exclusivity_days";

export interface BriefSuggestion {
  field: BriefField;
  value: string | number | string[];
  confidence: number;
  /** confidence >= 0.7; otherwise the card says "Please check". */
  sure: boolean;
  quote: string | null;
}

export interface BriefDraft {
  campaign_id: string;
  parser_version: string;
  requires_confirmation: true;
  suggestions: BriefSuggestion[];
  target_audience: string | null;
  key_messages: string[];
  unmapped_text: string[];
  ai_used: boolean;
  note: string | null;
  run_id: string | null;
}
