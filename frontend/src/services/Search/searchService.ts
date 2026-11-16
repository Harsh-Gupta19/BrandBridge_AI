import { api } from "@/services/apiClient";

// Mirrors backend/app/schemas/search.py.
export type SearchKind = "creators" | "campaigns" | "brands" | "products";

export interface SearchHit {
  kind: SearchKind;
  id: string;
  title: string;
  subtitle: string | null;
  reason: "name" | "similar";
  similarity: number | null;
  tags: string[];
  brand_id: string | null;
  campaign_id: string | null;
}

export interface SearchResult {
  query: string;
  groups: Partial<Record<SearchKind, SearchHit[]>>;
  semantic: boolean;
  encoder: string | null;
  latency_ms: number;
}

// Global search: one box, four groups. Paths are relative to /api/v1.
export const searchService = {
  search: (signal: AbortSignal, q: string, types?: SearchKind[], limit = 5) =>
    api.get<SearchResult>("/search", {
      signal,
      params: { q, types: types?.join(","), limit },
    }),
};
