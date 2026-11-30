import { api } from "@/services/apiClient";

import type {
  CampaignSearchPage,
  CampaignSearchQuery,
  CreatorBrandView,
  CreatorSearchPage,
  CreatorSearchQuery,
  BrandPublic,
  ExclusionPage,
  SuggestionsOut,
  GenerateResult,
  MatchDetail,
  MatchPlatform,
  OpportunitiesV2,
  PriceBand,
  RecommendationPage,
  RefreshResult,
  ShortlistCheck,
  StatusFilter,
} from "./types";

export interface RecommendationQuery {
  status?: StatusFilter;
  price_band?: PriceBand | null;
  platform?: MatchPlatform | null;
  limit?: number;
  offset?: number;
}

// Matching v3.1 calls (behind VITE_MATCHING_V2_ENABLED). Paths are relative to /api/v1.
export const matchingService = {
  /** E01: score every creator for the campaign and store the set. */
  generate: (signal: AbortSignal, campaignId: string) =>
    api.post<GenerateResult>(`/campaigns/${campaignId}/recommendations/generate`, undefined, {
      signal,
    }),
  /** E01: the stored ranking; filters first, then the page. */
  recommendations: (signal: AbortSignal, campaignId: string, query: RecommendationQuery = {}) =>
    api.get<RecommendationPage>(`/campaigns/${campaignId}/recommendations`, {
      signal,
      params: {
        status: query.status ?? "all",
        price_band: query.price_band ?? undefined,
        platform: query.platform ?? undefined,
        limit: query.limit ?? 20,
        offset: query.offset ?? 0,
      },
    }),
  /** E03: left out or flagged, by rule × outcome, with a recovery suggestion. */
  exclusions: (
    signal: AbortSignal,
    campaignId: string,
    query: { rule?: string; outcome?: "FAIL" | "REVIEW"; offset?: number } = {},
  ) =>
    api.get<ExclusionPage>(`/campaigns/${campaignId}/exclusions`, {
      signal,
      params: {
        rule: query.rule || undefined,
        outcome: query.outcome,
        offset: query.offset ?? 0,
        // counts and list now; the recovery suggestions load separately (A3)
        suggest: false,
      },
    }),
  /** E03: what one relaxed rule would recover (computed once per run, loaded after the page). */
  exclusionSuggestions: (signal: AbortSignal, campaignId: string) =>
    api.get<SuggestionsOut>(`/campaigns/${campaignId}/exclusions/suggestions`, { signal }),
  /** E02 (brand) / B12 (creator): the API shapes it for the caller. */
  match: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.get<MatchDetail>(`/matches/${campaignId}/${creatorId}`, { signal }),
  /** E05: the shortlist's total ask against the campaign budget. */
  /** E04: a creator in the campaign's list, as its brand sees them. */
  creatorForBrand: (signal: AbortSignal, campaignId: string, creatorId: string) =>
    api.get<CreatorBrandView>(`/campaigns/${campaignId}/creators/${creatorId}`, { signal }),
  shortlistCheck: (signal: AbortSignal, campaignId: string, creatorIds: string[]) =>
    api.post<ShortlistCheck>(
      `/campaigns/${campaignId}/shortlist/check`,
      { creator_ids: creatorIds },
      { signal },
    ),
  /** B11: her stored opportunities (the same route as before, new sections with the flag). */
  opportunities: (signal: AbortSignal, offset = 0) =>
    api.get<OpportunitiesV2>("/creators/me/opportunities", {
      signal,
      params: { offset, limit: 10 },
    }),
  refreshOpportunities: (signal: AbortSignal) =>
    api.post<RefreshResult>("/creators/me/opportunities/refresh", undefined, { signal }),
  /** B16. */
  brandPublic: (signal: AbortSignal, brandId: string) =>
    api.get<BrandPublic>(`/brands/${brandId}/public`, { signal }),
  /** A05 / A05c / A04: campaigns open to me that match the words, best for me first. */
  searchCampaigns: (signal: AbortSignal, query: CampaignSearchQuery) =>
    api.get<CampaignSearchPage>("/creators/me/search/campaigns", {
      signal,
      params: { ...query, platform: query.platform ?? undefined },
    }),
  /** A05b / A04b: creators who match the words, ranked for my campaign like Discover. */
  searchCreators: (signal: AbortSignal, campaignId: string, query: CreatorSearchQuery) =>
    api.get<CreatorSearchPage>(`/campaigns/${campaignId}/search/creators`, {
      signal,
      params: { ...query, platform: query.platform ?? undefined },
    }),
};
