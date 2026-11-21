import { api } from "@/services/apiClient";
import type { Taxonomy } from "@/types/taxonomy";

// Content taxonomy (ids, names, parents). Paths are relative to /api/v1.
export const taxonomyService = {
  get: (signal: AbortSignal) => api.get<Taxonomy>("/taxonomy", { signal }),
};
