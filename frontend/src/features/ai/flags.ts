/** The AI cards on the match page ("Why this match?", proposal draft). Off by default. */
export const isAiChainsEnabled = (): boolean => import.meta.env.VITE_AI_CHAINS_ENABLED === "true";
