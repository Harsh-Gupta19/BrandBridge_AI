/** Knowledge (ask your documents) is shown only when VITE_RAG_ENABLED is "true". */
export const isRagEnabled = (): boolean => import.meta.env.VITE_RAG_ENABLED === "true";

/** The AI sample guideline label and citation marker (R8), only when
 * VITE_RAG_SAMPLE_GUIDELINES_ENABLED is "true" (the API's RAG_SAMPLE_GUIDELINES_ENABLED). */
export const isSampleGuidelinesEnabled = (): boolean =>
  import.meta.env.VITE_RAG_SAMPLE_GUIDELINES_ENABLED === "true";
