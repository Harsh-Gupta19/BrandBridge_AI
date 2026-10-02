import { api } from "@/services/apiClient";
import type { HealthResponse } from "./types";

export const healthService = {
  get: async (signal?: AbortSignal): Promise<HealthResponse> => {
    const { data } = await api.get<HealthResponse>("/health", { signal });
    return data;
  },
};
