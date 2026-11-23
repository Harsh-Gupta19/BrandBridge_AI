import { isAxiosError, type AxiosResponse } from "axios";

import { api } from "@/services/apiClient";

import type {
  AddByHandleRequest,
  BrandDashboard,
  BrandDocument,
  BrandFound,
  BrandProfile,
  BrandProfileWrite,
} from "./types";

// Brand profile calls. Paths are relative to /api/v1.
export const brandService = {
  /** The signed-in brand's profile, or `null` while it hasn't started (the API answers 404). */
  getMine: async (signal: AbortSignal): Promise<AxiosResponse<BrandProfile | null>> => {
    try {
      return await api.get<BrandProfile>("/brands/me", { signal });
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) {
        return { ...error.response, data: null };
      }
      throw error;
    }
  },
  /** First save: usually the first connected account. */
  create: (signal: AbortSignal, body: BrandProfileWrite) =>
    api.post<BrandProfile>("/brands", body, { signal }),
  /** Every later step saves its own sections here. */
  update: (signal: AbortSignal, brandId: string, body: BrandProfileWrite) =>
    api.put<BrandProfile>(`/brands/${brandId}`, body, { signal }),
  /** D02: which fields the accounts filled in, and from which account. */
  getFound: (signal: AbortSignal) => api.get<BrandFound>("/brands/me/setup/found", { signal }),
  /** D01 "Add by handle instead": saved without signing in. */
  addByHandle: (signal: AbortSignal, brandId: string, body: AddByHandleRequest) =>
    api.post<BrandProfile>(`/brands/${brandId}/social-accounts`, body, { signal }),
  /** The brand's documents with ingest status (Knowledge page). */
  listMyDocuments: (signal: AbortSignal) =>
    api.get<BrandDocument[]>("/brands/me/documents", { signal }),
  /** One document, for polling while it is PENDING / PROCESSING. */
  getMyDocument: (signal: AbortSignal, documentId: string) =>
    api.get<BrandDocument>(`/brands/me/documents/${documentId}`, { signal }),
  /** D04: a creator-guidelines PDF; ingestion runs on the server. */
  uploadDocument: (signal: AbortSignal, brandId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.post<BrandDocument>(`/brands/${brandId}/documents`, form, { signal });
  },
  /** D05. */
  getDashboard: (signal: AbortSignal) =>
    api.get<BrandDashboard>("/brands/me/dashboard", { signal }),
};
