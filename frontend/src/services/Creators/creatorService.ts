import { isAxiosError, type AxiosResponse } from "axios";

import { api } from "@/services/apiClient";

import type {
  ContentItemPage,
  ContentItemQuery,
  CreatorProfile,
  CreatorProfileWrite,
  CreatorPublicView,
} from "./types";

// Creator profile calls. Paths are relative to /api/v1.
export const creatorService = {
  /** The signed-in creator's profile, or `null` while they haven't started (the API answers 404). */
  getMine: async (signal: AbortSignal): Promise<AxiosResponse<CreatorProfile | null>> => {
    try {
      return await api.get<CreatorProfile>("/creators/me", { signal });
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) {
        return { ...error.response, data: null };
      }
      throw error;
    }
  },
  /** First save: built from the first connected account. */
  create: (signal: AbortSignal, body: CreatorProfileWrite) =>
    api.post<CreatorProfile>("/creators", body, { signal }),
  /** Every later step saves its own sections here. */
  update: (signal: AbortSignal, creatorId: string, body: CreatorProfileWrite) =>
    api.put<CreatorProfile>(`/creators/${creatorId}`, body, { signal }),
  /** Posts read from the connected platforms, newest first, with likes and comments. */
  /** E04: the public view a brand sees. */
  publicView: (signal: AbortSignal, creatorId: string, campaignId?: string | null) =>
    api.get<CreatorPublicView>(`/creators/${creatorId}`, {
      signal,
      params: campaignId ? { campaign_id: campaignId } : undefined,
    }),
  listContent: (signal: AbortSignal, creatorId: string, query: ContentItemQuery = {}) =>
    api.get<ContentItemPage>(`/creators/${creatorId}/content`, { signal, params: query }),
};
