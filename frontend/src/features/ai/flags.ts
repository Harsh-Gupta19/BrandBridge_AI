/** E02 "In a sentence" and its note (screens v8). Off by default; needs AI_CHAINS_ENABLED on the API. */
export const isAiChainsEnabled = (): boolean => import.meta.env.VITE_AI_CHAINS_ENABLED === "true";

/** E05's drafts through the LangGraph flow (start → approval interrupt → resume) instead of one
 * chain call per creator. Same screen. Off by default; needs AI_WORKFLOW_ENABLED on the API. */
export const isAiWorkflowEnabled = (): boolean => import.meta.env.VITE_AI_WORKFLOW_ENABLED === "true";
