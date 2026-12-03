import { api } from "@/services/apiClient";

import type { ProjectAnswer, ProjectMeta } from "./types";

// Public endpoints: they work before and after sign-in. The shared axios instance adds the
// Authorization header when a user is signed in; the server ignores it for these routes.
export const projectAssistantService = {
  meta: (signal?: AbortSignal) => api.get<ProjectMeta>("/project-assistant/meta", { signal }),
  ask: (question: string, signal?: AbortSignal) =>
    api.post<ProjectAnswer>("/project-assistant/ask", { question }, { signal }),
};
