import { api } from "@/services/apiClient";

export type SearchKind = "brand" | "campaign" | "creator";

export interface SearchResult {
  query: string;
  items: {
    kind: SearchKind;
    id: string;
    title: string;
    snippet: string;
    brand_id: string | null;
    semantic_similarity: number;
    lexical_score: number;
    rank_score: number;
    reason: string;
  }[];
  counts: Record<SearchKind, number>;
  total: number;
  corpus_version: string;
}

export const searchService = {
  search: (signal: AbortSignal, q: string, kind?: SearchKind, offset = 0) =>
    api.get<SearchResult>("/search", { signal, params: { q, kind, offset, limit: 10 } }),
};
