import {
  Building2,
  CircleUserRound,
  FileText,
  House,
  type LucideIcon,
  Megaphone,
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

export type NavItem = { to: string; labelKey: TranslationKey; icon: LucideIcon };

export const dashboardNavItems: NavItem[] = [
  { to: paths.dashboard.home, labelKey: "nav.home", icon: House },
  { to: paths.dashboard.creatorPortal, labelKey: "nav.creatorPortal", icon: UserRoundPen },
  { to: paths.dashboard.brandPortal, labelKey: "nav.brandPortal", icon: Building2 },
  { to: paths.dashboard.campaigns, labelKey: "nav.campaigns", icon: Megaphone },
  { to: paths.dashboard.creators, labelKey: "nav.creators", icon: Users },
  { to: paths.dashboard.recommendations, labelKey: "nav.recommendations", icon: Sparkles },
  { to: paths.dashboard.proposals, labelKey: "nav.proposals", icon: FileText },
  { to: paths.dashboard.profile, labelKey: "nav.profile", icon: CircleUserRound },
];
