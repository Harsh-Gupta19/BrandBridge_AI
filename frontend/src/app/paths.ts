import {
  BookOpenText,
  Building2,
  CircleUserRound,
  FileText,
  Handshake,
  House,
  type LucideIcon,
  Megaphone,
  MessagesSquare,
  Sparkles,
  UserSearch,
} from "lucide-react";

import { isRagEnabled } from "@/features/knowledge/flags";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import type { TranslationKey } from "@/i18n";
import type { UserRole } from "@/services/Auth/types";

// Single source of truth for every URL in the app.
// Pages link with these instead of hardcoded strings, so a URL change is a one-line edit.
export const paths = {
  login: "/login",
  register: "/register",
  forgotPassword: "/forgot-password",
  dashboard: {
    root: "/dashboard",
    home: "/dashboard/home",
    search: "/dashboard/search",
    opportunities: "/dashboard/opportunities",
    /** Brand: documents and "ask your documents" (behind VITE_RAG_ENABLED). */
    knowledge: "/dashboard/knowledge",
    /** B15a filtered to one brand (creator). */
    knowledgeForBrand: (brandId: string) => `/dashboard/knowledge?brand=${brandId}`,
    /** B15 · Ask about one campaign's rules (creator). */
    knowledgeCampaign: (campaignId: string) => `/dashboard/knowledge/campaigns/${campaignId}`,
    knowledgeCampaignPattern: "/dashboard/knowledge/campaigns/:campaignId",
    profile: "/dashboard/profile",
    /** B17 · Content insights (creator). */
    profileContent: "/dashboard/profile/content",
    campaigns: "/dashboard/campaigns",
    campaignDetail: (id: string) => `/dashboard/campaigns/${id}`,
    /** Matching v3.1 (VITE_MATCHING_V2_ENABLED): E01 + E05, E03, E02 / B12, B16. */
    campaignRecommendations: (id: string) => `/dashboard/campaigns/${id}/recommendations`,
    /** Matching v3.1: the brand's Discover tab (its live campaigns → E01). */
    discover: "/dashboard/discover",
    campaignExclusions: (id: string) => `/dashboard/campaigns/${id}/exclusions`,
    /** E04: a creator in a campaign's list, as the brand sees them. */
    campaignCreator: (id: string, creatorId: string) => `/dashboard/campaigns/${id}/creators/${creatorId}`,
    /** E05: invite the shortlisted creators of a campaign. */
    campaignInvite: (id: string, creatorIds: string[]) =>
      `/dashboard/campaigns/${id}/invite?creators=${creatorIds.map(encodeURIComponent).join(",")}`,
    match: (campaignId: string, creatorId: string) =>
      `/dashboard/matches/${campaignId}/${creatorId}`,
    brandPublic: (id: string) => `/dashboard/brands/${id}`,
    /** New campaign (D07 → D09). `first` marks the brand's first campaign, inside setup. */
    newCampaign: {
      root: "/dashboard/campaigns/new",
      describe: (id?: string) =>
        id ? `/dashboard/campaigns/${id}/describe` : "/dashboard/campaigns/new",
      review: (id: string) => `/dashboard/campaigns/${id}/review`,
      discovery: (id: string) => `/dashboard/campaigns/${id}/discovery`,
    },
    brandSetup: {
      root: "/dashboard/setup/brand",
      accounts: "/dashboard/setup/brand/accounts",
      /**
       * The brand connect dialog. Also the OAuth redirect URI for brands, e.g.
       * …/setup/brand/accounts/connect/youtube (creators use …/setup/creator/…).
       */
      connect: (platform: string) =>
        `/dashboard/setup/brand/accounts/connect/${platform.toLowerCase()}`,
      connectPattern: "/dashboard/setup/brand/accounts/connect/:platform",
      found: "/dashboard/setup/brand/accounts/found",
      company: "/dashboard/setup/brand/company",
      products: "/dashboard/setup/brand/products",
      complete: "/dashboard/setup/brand/complete",
    },
    creators: "/dashboard/creators",
    creatorDetail: (id: string) => `/dashboard/creators/${id}`,
    recommendations: "/dashboard/recommendations",
    proposals: "/dashboard/proposals",
    /** E06: the brand's list filtered to one campaign. */
    proposalsFor: (campaignId: string) => `/dashboard/proposals?campaign=${campaignId}`,
    /** C02 / C04 (with C05 inside). */
    proposalDetail: (id: string) => `/dashboard/proposals/${id}`,
    /** C04 opened straight on one move (E06 "Accept / Counter / Decline"). */
    proposalMove: (id: string, move: "accept" | "counter" | "decline") =>
      `/dashboard/proposals/${id}?move=${move}`,
    /** E08 Campaign results, creator by creator. */
    campaignResults: (id: string) => `/dashboard/campaigns/${id}/results`,
    /** E07 Collaborations board (C07 workspace cards for the creator). */
    collaborations: "/dashboard/collaborations",
    /** E07 board for one campaign. */
    collaborationsFor: (campaignId: string) =>
      `/dashboard/collaborations?campaign_id=${campaignId}`,
    /** C06 Agreement, C07 Active workspace, C08 Delivered and measured. */
    collaborationDetail: (id: string) => `/dashboard/collaborations/${id}`,
    /** B12 for the creator: the campaign as matched to them (matching v3.1). */
    opportunityDetail: (campaignId: string, creatorId: string) =>
      `/dashboard/matches/${campaignId}/${creatorId}`,
    /** C01 Apply to a campaign. */
    opportunityApply: (campaignId: string) => `/dashboard/opportunities/${campaignId}/apply`,
    /** F01-F05 Wall. */
    wall: "/dashboard/wall",
    wallPost: (id: string) => `/dashboard/wall/${id}`,
    /** The Wall feed on one filter tab (OPEN_CALL, RESULT, IDEA, FOLLOWING). */
    wallTab: (tab: string) => `/dashboard/wall?tab=${tab}`,
    /** F03 New post: the Wall with the composer dialog open, optionally on one of my drafts. */
    wallNewPost: (draftId?: string) =>
      draftId ? `/dashboard/wall?draft=${draftId}` : "/dashboard/wall?new=1",
    /** F05 My Wall activity. */
    wallMe: "/dashboard/wall/me",
    /** E04 from a proposal: the creator as the brand sees them for that campaign. */
    creatorDetailFor: (creatorId: string, campaignId: string) =>
      `/dashboard/campaigns/${campaignId}/creators/${creatorId}`,
    creatorSetup: {
      root: "/dashboard/setup/creator",
      accounts: "/dashboard/setup/creator/accounts",
      /**
       * The connect dialog for one platform. Also the OAuth redirect URI: Instagram and YouTube
       * send the creator back here after sign-in, e.g. …/accounts/connect/youtube.
       */
      connect: (platform: string) =>
        `/dashboard/setup/creator/accounts/connect/${platform.toLowerCase()}`,
      connectPattern: "/dashboard/setup/creator/accounts/connect/:platform",
      firstSync: "/dashboard/setup/creator/accounts/sync",
      basics: "/dashboard/setup/creator/profile/basics",
      content: "/dashboard/setup/creator/profile/content",
      ratesAvailability: "/dashboard/setup/creator/rates",
      values: "/dashboard/setup/creator/values",
      review: "/dashboard/setup/creator/review",
    },
  },
} as const;

export type NavItem = {
  to: string;
  labelKey: TranslationKey;
  icon: LucideIcon;
  roles?: UserRole[];
  /** Shown only when this returns true (a feature flag). */
  enabled?: () => boolean;
};

// The second header row (v9): each role sees its own tabs. Search lives in the header, Home holds
// the setup checklist or the dashboard, so the old Search / Portal / Creators / Recommendations
// tabs are gone (their pages stay reachable by URL).
export const dashboardNavItems: NavItem[] = [
  { to: paths.dashboard.home, labelKey: "nav.home", icon: House },
  {
    to: paths.dashboard.opportunities,
    labelKey: "opportunities.title",
    icon: Sparkles,
    roles: ["CREATOR"],
  },
  { to: paths.dashboard.campaigns, labelKey: "nav.campaigns", icon: Megaphone, roles: ["BRAND"] },
  {
    to: paths.dashboard.discover,
    labelKey: "matching.discover.nav",
    icon: UserSearch,
    roles: ["BRAND"],
    enabled: isMatchingV2Enabled,
  },
  { to: paths.dashboard.proposals, labelKey: "nav.proposals", icon: FileText },
  { to: paths.dashboard.collaborations, labelKey: "nav.collaborations", icon: Handshake },
  {
    to: paths.dashboard.knowledge,
    labelKey: "nav.knowledge",
    icon: BookOpenText,
    roles: ["BRAND"],
    enabled: isRagEnabled,
  },
  // The creator's Knowledge tab (B15a); the brand's (D10) is the item above.
  {
    to: paths.dashboard.knowledge,
    labelKey: "nav.knowledge",
    icon: BookOpenText,
    roles: ["CREATOR"],
    enabled: isRagEnabled,
  },
  // F01-F05 Wall, for both roles.
  { to: paths.dashboard.wall, labelKey: "nav.wall", icon: MessagesSquare },
  { to: paths.dashboard.profile, labelKey: "nav.myProfile", icon: CircleUserRound, roles: ["CREATOR"] },
  { to: paths.dashboard.profile, labelKey: "nav.brandProfile", icon: Building2, roles: ["BRAND"] },
];
