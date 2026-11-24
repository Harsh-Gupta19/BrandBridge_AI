/** Knowledge (ask your documents) is shown only when VITE_RAG_ENABLED is "true". */
export const isRagEnabled = (): boolean => import.meta.env.VITE_RAG_ENABLED === "true";
