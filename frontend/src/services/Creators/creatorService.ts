import { isAxiosError, type AxiosResponse } from "axios";

import { api } from "@/services/apiClient";
import type {
  ContentInsights,
  InsightPost,
  InsightPostsPage,
  InsightsFilter,
  TopicFix,
} from "@/types/contentInsights";
import type {
  ContentAnalysisRunRequest,
  ContentEdits,
  CreatorContentAnalysis,
} from "@/types/creatorAnalysis";

import type {
  ContentItemPage,
  ContentItemQuery,
  CreatorProfile,
  CreatorProfileWrite,
} from "./types";

// Creator profile calls. Paths are relative to /api/v1.
export const creatorService = {
  getAnalysis: (signal: AbortSignal, creatorId: string) =>
    api.get<CreatorContentAnalysis>(`/creators/${creatorId}/content-analysis`, { signal }),
  /** Ask the worker to analyse the creator's posts (idempotent: an open request is kept). */
  requestAnalysis: (signal: AbortSignal, creatorId: string) =>
    api.post<ContentAnalysisRunRequest>(`/creators/${creatorId}/content-analysis/run`, undefined, {
      signal,
    }),
  /** Save the creator's own added / removed categories and topics (replaces the previous set). */
  saveAnalysisEdits: (signal: AbortSignal, creatorId: string, body: ContentEdits) =>
    api.put<CreatorContentAnalysis>(`/creators/${creatorId}/content-analysis/edits`, body, {
      signal,
    }),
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
  /** B17: how the content models read the signed-in creator's posts (header and areas). */
  getInsights: (signal: AbortSignal) =>
    api.get<ContentInsights>("/creators/me/content-insights", { signal }),
  /** B17: one page of posts with their topic, language and paid labels. */
  getInsightPosts: (signal: AbortSignal, filter: InsightsFilter, offset: number, limit = 20) =>
    api.get<InsightPostsPage>("/creators/me/content-insights/posts", {
      signal,
      params: { filter, offset, limit },
    }),
  /** B17: fix one post's topic; used from the next analysis refresh. */
  fixTopic: (signal: AbortSignal, itemId: string, body: TopicFix) =>
    api.post<InsightPost>(`/creators/me/content-items/${itemId}/topic`, body, { signal }),
  /** Posts read from the connected platforms, newest first, with likes and comments. */
  listContent: (signal: AbortSignal, creatorId: string, query: ContentItemQuery = {}) =>
    api.get<ContentItemPage>(`/creators/${creatorId}/content`, { signal, params: query }),
};
