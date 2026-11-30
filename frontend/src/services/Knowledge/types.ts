// Ask your documents (docs/rag/README.md §16).
//   POST /knowledge/ask -> KnowledgeAnswer   (X-Active-Role picks brand or creator scope)

export type KnowledgeStatus = "ANSWERED" | "NOT_COVERED" | "OUT_OF_SCOPE";
export type KnowledgeRoute = "SEARCH" | "OPPORTUNITIES";
export type KnowledgeFallback = "none" | "extractive" | "search_only";
export type KnowledgeLanguage = "en" | "hi" | "hinglish";

export interface KnowledgeAskBody {
  question: string;
  campaign_id?: string;
  product_id?: string;
}

/** A source of the answer; `snippet` is up to 200 characters of that excerpt. */
export interface KnowledgeCitation {
  document_id: string;
  title: string;
  section_title: string | null;
  page_from: number | null;
  page_to: number | null;
  snippet: string;
  /** AI_SAMPLE_GUIDELINE: a sample guideline written by BrandBridge AI, not issued by the brand. */
  source_kind?: "DOCUMENT" | "AI_SAMPLE_GUIDELINE";
}

export interface KnowledgeAnswer {
  status: KnowledgeStatus;
  answer: string;
  route: KnowledgeRoute | null;
  /** The page that can help instead, for marketplace questions. */
  target: "search" | "opportunities" | null;
  fallback: KnowledgeFallback;
  language: KnowledgeLanguage;
  citations: KnowledgeCitation[];
  /** Set only when a cited source is an AI sample guideline (the label to show). */
  disclaimer?: string | null;
  cache_hit: boolean;
  prompt_version: string;
  latency_ms: number;
}
