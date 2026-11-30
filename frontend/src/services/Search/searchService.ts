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

export interface OpportunityResult {
  creator_name: string;
  total: number;
  as_of: string;
  eligible_count: number;
  items: {
    campaign_id: string;
    title: string;
    brief_excerpt: string;
    eligibility: string;
    review_flags: string[];
    brand_side_score: number;
    creator_side_score: number;
    reciprocal_score: number;
  }[];
  excluded: { campaign_id: string; title: string; reasons: string[] }[];
  creator_gate_excluded: { campaign_id: string; title: string; reasons: string[] }[];
}

/** A04 / A04b "Documents": a passage of a document the active role may read. */
export interface DocumentHit {
  document_id: string;
  title: string;
  page: number | null;
  snippet: string;
}

// The active role (X-Active-Role) is added to every request by the apiClient interceptor.
export const searchService = {
  search: (signal: AbortSignal, q: string, kind?: SearchKind, offset = 0) =>
    api.get<SearchResult>("/search", {
      signal,
      params: { q, kind, offset, limit: 10 },
    }),
  opportunities: (signal: AbortSignal, offset = 0) =>
    api.get<OpportunityResult>("/creators/me/opportunities", {
      signal,
      params: { offset, limit: 10 },
    }),
  /** Documents whose text matches the words (keyword search, scoped to the active role). */
  documents: (signal: AbortSignal, q: string) =>
    api.get<{ query: string; items: DocumentHit[] }>("/search/documents", { signal, params: { q, limit: 3 } }),
};
