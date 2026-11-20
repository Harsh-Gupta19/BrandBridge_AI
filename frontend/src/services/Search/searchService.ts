import { api } from "@/services/apiClient";
import { useAuthStore } from "@/features/auth/authStore";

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

function roleHeaders() {
  const { activeRole, user } = useAuthStore.getState();
  const role = activeRole ?? user?.roles[0];
  return role ? { "X-Active-Role": role } : undefined;
}

export const searchService = {
  search: (signal: AbortSignal, q: string, kind?: SearchKind, offset = 0) =>
    api.get<SearchResult>("/search", {
      signal,
      headers: roleHeaders(),
      params: { q, kind, offset, limit: 10 },
    }),
  opportunities: (signal: AbortSignal, offset = 0) =>
    api.get<OpportunityResult>("/creators/me/opportunities", {
      signal,
      params: { offset, limit: 10 },
    }),
};
