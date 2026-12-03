/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string;
  readonly VITE_API_PREFIX: string;
  /** "true" shows the model summary card on the content step instead of the keyword analysis. */
  readonly VITE_CONTENT_ANALYSIS_ENABLED?: string;
  /** "true" shows Knowledge (ask your documents): the brand page and the creator campaign panel. */
  readonly VITE_RAG_ENABLED?: string;
  /** "true" shows the AI sample guideline label under answers and marks sample citations. Needs
   * RAG_SAMPLE_GUIDELINES_ENABLED=true on the API. */
  readonly VITE_RAG_SAMPLE_GUIDELINES_ENABLED?: string;
  /** "true" shows saved Ask conversations (history list, new conversation, delete). Needs
   * RAG_CONVERSATIONS_ENABLED=true on the API. */
  readonly VITE_RAG_CONVERSATIONS_ENABLED?: string;
  /** "true" shows the Matching v3.1 screens (recommendations, match detail, exclusions, shortlist
   * check, opportunity sections, brand page, D08 terms). Off: today's screens. */
  readonly VITE_MATCHING_V2_ENABLED?: string;
  /** "true" shows E02 "In a sentence" (the AI summary of a match, screens v8). Needs
   * AI_CHAINS_ENABLED=true on the API. */
  readonly VITE_AI_CHAINS_ENABLED?: string;
  /** "true": E05 drafts through the LangGraph flow. Needs AI_WORKFLOW_ENABLED. */
  readonly VITE_AI_WORKFLOW_ENABLED?: string;
  /** "true" shows the floating "Ask about this project" assistant on every page. */
  readonly VITE_PROJECT_ASSISTANT_ENABLED?: string;
}
