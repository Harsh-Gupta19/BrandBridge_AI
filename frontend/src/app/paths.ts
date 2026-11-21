import {
  BookOpen,
  Building2,
  CircleUserRound,
  FileText,
  Handshake,
  House,
  type LucideIcon,
  Megaphone,
  MessagesSquare,
  Sparkles,
  Users,
} from "lucide-react";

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
    /** Main's creator suggestions page (reached by URL). */
    opportunitySuggestions: "/dashboard/opportunities",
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
    /** E06: the brand's list filtered to one campaign. */
    proposalsFor: (campaignId: string) => `/dashboard/proposals?campaign=${campaignId}`,
    proposalDetail: (id: string) => `/dashboard/proposals/${id}`,
    /** C04 opened straight on one move (E06 "Accept / Counter / Decline"). */
    proposalMove: (id: string, move: "accept" | "counter" | "decline") =>
      `/dashboard/proposals/${id}?move=${move}`,
    collaborations: "/dashboard/collaborations",
    /** E07 board for one campaign. */
    collaborationsFor: (campaignId: string) =>
      `/dashboard/collaborations?campaign_id=${campaignId}`,
    wall: "/dashboard/wall",
    search: "/dashboard/search",
    searchFor: (q: string) => `/dashboard/search?q=${encodeURIComponent(q)}`,
    wallPost: (id: string) => `/dashboard/wall/${id}`,
    /** The Wall feed on one filter tab (OPEN_CALL, RESULT, IDEA, FOLLOWING). */
    wallTab: (tab: string) => `/dashboard/wall?tab=${tab}`,
    /** F03 New post: the Wall with the composer dialog open, optionally on one of my drafts. */
    wallNewPost: (draftId?: string) =>
      draftId ? `/dashboard/wall?draft=${draftId}` : "/dashboard/wall?new=1",
    /** F05 My Wall activity. */
    wallMe: "/dashboard/wall/me",
    collaborationDetail: (id: string) => `/dashboard/collaborations/${id}`,
    /** A06 Notifications (derived inbox) and A07 Account settings. */
    notifications: "/dashboard/notifications",
    settings: "/dashboard/settings",
    /** A07 scrolled to its Notifications card (the bell's "Notification settings"). */
    notificationSettings: "/dashboard/settings#settings-notifications",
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
    /** B15 from the menu: opens the first brand in the creator's feed. */
    knowledge: "/dashboard/creator-portal/knowledge",
    myProfile: "/dashboard/creator-portal/profile",
    /** B13 opened on one of its tabs (e.g. "accounts" from a Reconnect link, "rates" for the floor). */
    myProfileTab: (tab: "accounts" | "profile" | "rates" | "values") =>
      `/dashboard/creator-portal/profile?tab=${tab}`,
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

export type NavItem = {
  to: string;
  labelKey: TranslationKey;
  icon: LucideIcon;
  /** Whether this item is the current section for a URL (a section spans several pages). */
  isActive: (pathname: string) => boolean;
  /**
   * The inbox category whose count shows as a badge on the item: what needs the user's action
   * there (`GET /notifications` → `counts`).
   */
  badge?: "proposals" | "collaborations";
};

/** True on `base` and on every page below it. */
const under = (pathname: string, base: string) =>
  pathname === base || pathname.startsWith(`${base}/`);

const d = paths.dashboard;

/** A campaign's discovery pages (E01 ranked list, E03 left out, E05 invite, approval). */
const isDiscovery = (pathname: string) =>
  /^\/dashboard\/campaigns\/[^/]+\/(recommendations|excluded|invite|approve)(\/|$)/.test(pathname);

/** B15, reached from the menu or from one campaign. */
const isKnowledge = (pathname: string) =>
  under(pathname, d.knowledge) || pathname.endsWith("/knowledge");

// Header row 2 (v8 shell): one menu per role, in the order people use the pages.
const creatorNavItems: NavItem[] = [
  {
    to: d.home,
    labelKey: "nav.home",
    icon: House,
    isActive: (p) => p === d.home || p === d.creatorPortal || under(p, d.creatorSetup.root),
  },
  {
    to: d.opportunities,
    labelKey: "nav.opportunities",
    icon: Sparkles,
    isActive: (p) =>
      !isKnowledge(p) && (under(p, d.opportunities) || under(p, `${d.creatorPortal}/brands`)),
  },
  {
    to: d.proposals,
    labelKey: "nav.proposals",
    icon: FileText,
    isActive: (p) => under(p, d.proposals),
    badge: "proposals",
  },
  {
    to: d.collaborations,
    labelKey: "nav.collaborations",
    icon: Handshake,
    isActive: (p) => under(p, d.collaborations),
    badge: "collaborations",
  },
  { to: d.knowledge, labelKey: "nav.knowledge", icon: BookOpen, isActive: isKnowledge },
  { to: d.wall, labelKey: "nav.wall", icon: MessagesSquare, isActive: (p) => under(p, d.wall) },
  {
    to: d.myProfile,
    labelKey: "nav.myProfile",
    icon: CircleUserRound,
    isActive: (p) => under(p, d.myProfile) || under(p, d.myAvailability),
  },
];

const brandNavItems: NavItem[] = [
  {
    to: d.home,
    labelKey: "nav.home",
    icon: House,
    isActive: (p) =>
      p === d.home ||
      p === d.brandPortal ||
      (under(p, d.brandSetup.root) && p !== d.brandSetup.company && p !== d.brandSetup.products),
  },
  {
    to: d.campaigns,
    labelKey: "nav.campaigns",
    icon: Megaphone,
    isActive: (p) => under(p, d.campaigns) && !isDiscovery(p),
  },
  {
    to: d.recommendations,
    labelKey: "nav.discover",
    icon: Users,
    isActive: (p) => isDiscovery(p) || under(p, d.recommendations) || under(p, d.creators),
  },
  {
    to: d.proposals,
    labelKey: "nav.proposals",
    icon: FileText,
    isActive: (p) => under(p, d.proposals),
    badge: "proposals",
  },
  {
    to: d.collaborations,
    labelKey: "nav.collaborations",
    icon: Handshake,
    isActive: (p) => under(p, d.collaborations),
    badge: "collaborations",
  },
  {
    to: d.brandSetup.products,
    labelKey: "nav.knowledge",
    icon: BookOpen,
    isActive: (p) => p === d.brandSetup.products,
  },
  { to: d.wall, labelKey: "nav.wall", icon: MessagesSquare, isActive: (p) => under(p, d.wall) },
  {
    to: d.brandSetup.company,
    labelKey: "nav.brandProfile",
    icon: Building2,
    isActive: (p) => p === d.brandSetup.company,
  },
];

export const navItemsFor = (role: UserRole | null | undefined): NavItem[] =>
  role === "CREATOR" ? creatorNavItems : brandNavItems;

/**
 * The role a page belongs to, when it exists for one role only (null: both roles share it).
 * The shell switches a dual-role account to that role when such a page is opened by URL or
 * link, so the menu, the accent and `X-Active-Role` always match the page on screen.
 */
export const roleForPath = (pathname: string): "CREATOR" | "BRAND" | null => {
  if (
    under(pathname, d.creatorPortal) ||
    under(pathname, d.creatorSetup.root) ||
    under(pathname, d.opportunitySuggestions)
  )
    return "CREATOR";
  if (
    under(pathname, d.brandPortal) ||
    under(pathname, d.brandSetup.root) ||
    under(pathname, d.campaigns) ||
    under(pathname, d.recommendations)
  )
    return "BRAND";
  return null;
};
