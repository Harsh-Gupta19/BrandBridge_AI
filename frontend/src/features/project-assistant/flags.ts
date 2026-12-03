/** The "Ask about this project" chat bubble is shown only when VITE_PROJECT_ASSISTANT_ENABLED is "true". */
export const isProjectAssistantEnabled = (): boolean =>
  import.meta.env.VITE_PROJECT_ASSISTANT_ENABLED === "true";
