/** E02 "In a sentence" and its note (screens v8). Off by default; needs AI_CHAINS_ENABLED on the API. */
export const isAiChainsEnabled = (): boolean => import.meta.env.VITE_AI_CHAINS_ENABLED === "true";
