/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string;
  readonly VITE_API_PREFIX: string;
  /** "true" shows the model summary card on the content step instead of the keyword analysis. */
  readonly VITE_CONTENT_ANALYSIS_ENABLED?: string;
  /** "true" shows Knowledge (ask your documents): the brand page and the creator campaign panel. */
  readonly VITE_RAG_ENABLED?: string;
}
