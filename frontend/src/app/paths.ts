import {
  Building2,
  CircleUserRound,
  FileText,
  Handshake,
  House,
  type LucideIcon,
  Megaphone,
  MessagesSquare,
  Sparkles,
  UserRoundPen,
  Users,
} from "lucide-react";

import type { TranslationKey } from "@/i18n";

// Single source of truth for every URL in the app.
// Pages link with these instead of hardcoded strings, so a URL change is a one-line edit.
export const paths = {
  login: "/login",
  register: "/register",
  forgotPassword: "/forgot-password",
  dashboard: {
    root: "/dashboard",
    home: "/dashboard/home",
    profile: "/dashboard/profile",
    campaigns: "/dashboard/campaigns",
    campaignDetail: (id: string) => `/dashboard/campaigns/${id}`,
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
    /** E04 opened from a campaign: the page shows the match for that campaign. */
    creatorDetailFor: (id: string, campaignId: string) =>
      `/dashboard/creators/${id}?campaign_id=${campaignId}`,
    recommendations: "/dashboard/recommendations",
    /** Discovery for one campaign (E01 ranked list, E02 why, E03 left out). */
    campaignRecommendations: (id: string) => `/dashboard/campaigns/${id}/recommendations`,
    campaignWhyCreator: (id: string, creatorId: string) =>
      `/dashboard/campaigns/${id}/recommendations/${creatorId}`,
    campaignExclusions: (id: string) => `/dashboard/campaigns/${id}/excluded`,
    campaignApproval: (id: string) => `/dashboard/campaigns/${id}/approve`,
    /** E05 Invite the shortlist, with the chosen creators. */
    campaignInvite: (id: string, creatorIds: string[] = []) =>
      `/dashboard/campaigns/${id}/invite${creatorIds.length ? `?creators=${creatorIds.join(",")}` : ""}`,
    /** E08 Campaign results, creator by creator. */
    campaignResults: (id: string) => `/dashboard/campaigns/${id}/results`,
    proposals: "/dashboard/proposals",
    proposalDetail: (id: string) => `/dashboard/proposals/${id}`,
    collaborations: "/dashboard/collaborations",
    wall: "/dashboard/wall",
    search: "/dashboard/search",
    searchFor: (q: string) => `/dashboard/search?q=${encodeURIComponent(q)}`,
    wallPost: (id: string) => `/dashboard/wall/${id}`,
    /** F05 My Wall activity. */
    wallMe: "/dashboard/wall/me",
    collaborationDetail: (id: string) => `/dashboard/collaborations/${id}`,
    /** A06 Notifications (derived inbox) and A07 Account settings. */
    notifications: "/dashboard/notifications",
    settings: "/dashboard/settings",
    creatorPortal: "/dashboard/creator-portal",
    /** Creator side (B11 feed, B12 campaign, B13 profile, B14 availability, B16 brand). */
    opportunities: "/dashboard/creator-portal/opportunities",
    opportunityDetail: (campaignId: string) =>
      `/dashboard/creator-portal/opportunities/${campaignId}`,
    /** C01 Apply to a campaign. */
    opportunityApply: (campaignId: string) =>
      `/dashboard/creator-portal/opportunities/${campaignId}/apply`,
    brandView: (campaignId: string) => `/dashboard/creator-portal/brands/${campaignId}`,
    opportunityKnowledge: (campaignId: string) =>
      `/dashboard/creator-portal/opportunities/${campaignId}/knowledge`,
    myProfile: "/dashboard/creator-portal/profile",
    myAvailability: "/dashboard/creator-portal/availability",
    /** Dev tools: not in the nav, reached by URL. */
    dev: {
      categoryProbe: "/dashboard/dev/category-probe",
    },
    brandPortal: "/dashboard/brand-portal",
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

export type NavItem = { to: string; labelKey: TranslationKey; icon: LucideIcon };

export const dashboardNavItems: NavItem[] = [
  { to: paths.dashboard.home, labelKey: "nav.home", icon: House },
  { to: paths.dashboard.creatorPortal, labelKey: "nav.creatorPortal", icon: UserRoundPen },
  { to: paths.dashboard.brandPortal, labelKey: "nav.brandPortal", icon: Building2 },
  { to: paths.dashboard.campaigns, labelKey: "nav.campaigns", icon: Megaphone },
  { to: paths.dashboard.creators, labelKey: "nav.creators", icon: Users },
  { to: paths.dashboard.recommendations, labelKey: "nav.recommendations", icon: Sparkles },
  { to: paths.dashboard.proposals, labelKey: "nav.proposals", icon: FileText },
  { to: paths.dashboard.collaborations, labelKey: "nav.collaborations", icon: Handshake },
  { to: paths.dashboard.wall, labelKey: "nav.wall", icon: MessagesSquare },
  { to: paths.dashboard.profile, labelKey: "nav.profile", icon: CircleUserRound },
];
