import axios from "axios";

import { env } from "@/config/env";
import { useAuthStore } from "@/features/auth/authStore";

// One shared axios instance. Add auth headers / interceptors here, not in pages.
export const api = axios.create({
  baseURL: `${env.apiBaseUrl}${env.apiPrefix}`,
  headers: {
    Accept: "application/json",
  },
});

api.interceptors.request.use((config) => {
  const { token } = useAuthStore.getState();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

type RequestOptions = {
  signal?: AbortSignal;
};

export async function apiGet<TResponse>(
  path: string,
  options: RequestOptions = {},
): Promise<TResponse> {
  const response = await api.get<TResponse>(path, { signal: options.signal });
  return response.data;
}
