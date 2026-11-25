import {
  BookOpenText,
  Building2,
  CircleUserRound,
  FileText,
  House,
  type LucideIcon,
  Megaphone,
  Search,
  Sparkles,
  UserRoundPen,
  Users,
} from "lucide-react";

import { isRagEnabled } from "@/features/knowledge/flags";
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
    profile: "/dashboard/profile",
    campaigns: "/dashboard/campaigns",
    campaignDetail: (id: string) => `/dashboard/campaigns/${id}`,
    /** Matching v3.1 (VITE_MATCHING_V2_ENABLED): E01 + E05, E03, E02 / B12, B16. */
    campaignRecommendations: (id: string) => `/dashboard/campaigns/${id}/recommendations`,
    campaignExclusions: (id: string) => `/dashboard/campaigns/${id}/exclusions`,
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
    creatorPortal: "/dashboard/creator-portal",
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

export type NavItem = {
  to: string;
  labelKey: TranslationKey;
  icon: LucideIcon;
  roles?: UserRole[];
  /** Shown only when this returns true (a feature flag). */
  enabled?: () => boolean;
};

export const dashboardNavItems: NavItem[] = [
  { to: paths.dashboard.home, labelKey: "nav.home", icon: House },
  { to: paths.dashboard.search, labelKey: "search.title", icon: Search },
  {
    to: paths.dashboard.opportunities,
    labelKey: "opportunities.title",
    icon: Sparkles,
    roles: ["CREATOR"],
  },
  { to: paths.dashboard.creatorPortal, labelKey: "nav.creatorPortal", icon: UserRoundPen },
  { to: paths.dashboard.brandPortal, labelKey: "nav.brandPortal", icon: Building2 },
  { to: paths.dashboard.campaigns, labelKey: "nav.campaigns", icon: Megaphone },
  {
    to: paths.dashboard.knowledge,
    labelKey: "nav.knowledge",
    icon: BookOpenText,
    roles: ["BRAND"],
    enabled: isRagEnabled,
  },
  { to: paths.dashboard.creators, labelKey: "nav.creators", icon: Users },
  { to: paths.dashboard.recommendations, labelKey: "nav.recommendations", icon: Sparkles },
  { to: paths.dashboard.proposals, labelKey: "nav.proposals", icon: FileText },
  { to: paths.dashboard.profile, labelKey: "nav.profile", icon: CircleUserRound },
];
