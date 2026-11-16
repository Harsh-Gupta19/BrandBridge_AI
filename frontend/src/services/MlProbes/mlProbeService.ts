import { api } from "@/services/apiClient";

import type { CategoryProbeRequest, CategoryProbeResponse } from "./types";

// Dev-only probes; the API answers 404 unless ENABLE_ML_PROBES is on (the ML container).
export const mlProbeService = {
  categoryProbe: (signal: AbortSignal, body: CategoryProbeRequest) =>
    api.post<CategoryProbeResponse>("/ml/category-probe", body, { signal }),
};
