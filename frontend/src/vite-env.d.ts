/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string;
  readonly VITE_API_PREFIX: string;
  /** "true" shows the model summary card on the content step instead of the keyword analysis. */
  readonly VITE_CONTENT_ANALYSIS_ENABLED?: string;
  /** "true" shows Knowledge (ask your documents): the brand page and the creator campaign panel. */
  readonly VITE_RAG_ENABLED?: string;
  /** "true" shows the Matching v3.1 screens (recommendations, match detail, exclusions, shortlist
   * check, opportunity sections, brand page, D08 terms). Off: today's screens. */
  readonly VITE_MATCHING_V2_ENABLED?: string;
  /** "true" shows the AI cards on the match page ("Why this match?", proposal draft). Needs
   * AI_CHAINS_ENABLED=true on the API. */
  readonly VITE_AI_CHAINS_ENABLED?: string;
}
