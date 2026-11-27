import { Navigate, createBrowserRouter } from "react-router-dom";

import { RouteErrorScreen, RouteErrorScreenFullPage } from "@/components/ErrorScreen";

import { AnonymousOnly, RequireActiveRole, RequireAuth } from "@/features/auth/RouteGuards";
import type { BrandSetupRouteHandle } from "@/pages/dashboard/brand-setup/BrandSetupLayout";
import type { CampaignRouteHandle } from "@/pages/dashboard/campaign-setup/CampaignFlowLayout";
import type { SetupRouteHandle } from "@/pages/dashboard/creator-setup/CreatorSetupLayout";
import { BrandSetupStep } from "@/services/Brands/types";
import { CampaignStep } from "@/services/Campaigns/types";
import { CreatorSetupStep } from "@/services/Creators/types";

import { matchingRoutes } from "./matchingRoutes";
import { paths } from "./paths";

const setupStep = (step: CreatorSetupStep): SetupRouteHandle => ({ setupStep: step });
const brandStep = (step: BrandSetupStep): BrandSetupRouteHandle => ({ brandSetupStep: step });
const campaignStep = (step: CampaignStep): CampaignRouteHandle => ({ campaignStep: step });

// Every page file exports `Component`, so `lazy: () => import(...)` is all a route needs.
// The page downloads only when the user first navigates to it.
export const router = createBrowserRouter([
  {
    // Catches errors outside the dashboard shell (login, register, failed layout load).
    errorElement: <RouteErrorScreenFullPage />,
    children: [
      { index: true, element: <Navigate to={paths.dashboard.home} replace /> },
      {
        element: <AnonymousOnly />,
        children: [
          { path: paths.login, lazy: () => import("@/pages/login/LoginPage") },
          { path: paths.register, lazy: () => import("@/pages/register/RegisterPage") },
          {
            path: paths.forgotPassword,
            lazy: () => import("@/pages/forgot-password/ForgotPasswordPage"),
          },
        ],
      },
      {
        element: <RequireAuth />,
        children: [
          {
            path: paths.dashboard.root,
            lazy: () => import("@/pages/dashboard/DashboardLayout"),
            children: [
              {
                // Errors inside a dashboard page render here, so the header and nav stay usable.
                errorElement: <RouteErrorScreen />,
                children: [
                  { index: true, element: <Navigate to={paths.dashboard.home} replace /> },
                  { path: "home", lazy: () => import("@/pages/dashboard/home/HomePage") },
                  {
                    path: "search",
                    lazy: () => import("@/pages/dashboard/search/SearchPage"),
                  },
                  {
                    element: <RequireActiveRole role="CREATOR" />,
                    children: [
                      {
                        // B15 · Ask about one campaign's rules (behind VITE_RAG_ENABLED).
                        path: "knowledge/campaigns/:campaignId",
                        lazy: () => import("@/pages/dashboard/knowledge/CreatorAskPage"),
                      },
                      {
                        // B17 · Content insights (behind VITE_CONTENT_ANALYSIS_ENABLED).
                        path: "profile/content",
                        lazy: () => import("@/pages/dashboard/profile/content/ContentInsightsPage"),
                      },
                      {
                        path: "opportunities",
                        lazy: () => import("@/pages/dashboard/search/OpportunitiesPage"),
                      },
                      {
                        // C01 Apply to a campaign.
                        path: "opportunities/:id/apply",
                        lazy: () => import("@/pages/dashboard/creator-portal/ApplyPage"),
                      },
                    ],
                  },
                  {
                    path: "profile",
                    lazy: () => import("@/pages/dashboard/profile/UserProfilePage"),
                  },
                  {
                    // D10 for the brand role, B15a (draft) for the creator role.
                    path: "knowledge",
                    lazy: () => import("@/pages/dashboard/knowledge/KnowledgeByRolePage"),
                  },
                  {
                    path: "campaigns",
                    lazy: () => import("@/pages/dashboard/campaigns/CampaignsPage"),
                  },
                  {
                    path: "campaigns/:id",
                    lazy: () => import("@/pages/dashboard/campaigns/CampaignDetailPage"),
                  },
                  {
                    // E08 Campaign results (the API answers the owning brand only).
                    path: "campaigns/:id/results",
                    lazy: () => import("@/pages/dashboard/campaigns/results/CampaignResultsPage"),
                  },
                  ...matchingRoutes(),
                  {
                    path: "creators",
                    lazy: () => import("@/pages/dashboard/creators/CreatorsPage"),
                  },
                  {
                    path: "creators/:id",
                    lazy: () => import("@/pages/dashboard/creators/CreatorProfilePage"),
                  },
                  {
                    path: "recommendations",
                    lazy: () => import("@/pages/dashboard/recommendations/RecommendationsPage"),
                  },
                  {
                    // C03 (creator) / E06 (brand) Proposals.
                    path: "proposals",
                    lazy: () => import("@/pages/dashboard/proposals/ProposalsPage"),
                  },
                  // The old portals (D6): their links now lead to My profile / Brand profile.
                  { path: "creator-portal", element: <Navigate to={paths.dashboard.profile} replace /> },
                  { path: "brand-portal", element: <Navigate to={paths.dashboard.profile} replace /> },
                  {
                    // C02 invitation, C04 negotiation thread, C05 accept dialog.
                    path: "proposals/:id",
                    lazy: () => import("@/pages/dashboard/proposals/ProposalDetailPage"),
                  },
                  {
                    // E07 Collaborations board (the creator's cards too).
                    path: "collaborations",
                    lazy: () => import("@/pages/dashboard/collaborations/CollaborationsPage"),
                  },
                  {
                    // C06 Agreement, C07 Active workspace, C08 Delivered and measured.
                    path: "collaborations/:id",
                    lazy: () => import("@/pages/dashboard/collaborations/CollaborationDetailPage"),
                  },
                  // F01-F05 Wall (F03 is a dialog over the feed; F04 is the brand's feed).
                  { path: "wall", lazy: () => import("@/pages/dashboard/wall/WallPage") },
                  { path: "wall/me", lazy: () => import("@/pages/dashboard/wall/MyActivityPage") },
                  { path: "wall/:id", lazy: () => import("@/pages/dashboard/wall/WallThreadPage") },
                  {
                    element: <RequireActiveRole role="CREATOR" />,
                    children: [
                      {
                        // Creator setup (B01–B09). The layout loads the profile once for every step.
                        path: "setup/creator",
                        lazy: () => import("@/pages/dashboard/creator-setup/CreatorSetupLayout"),
                        children: [
                          {
                            index: true,
                            element: (
                              <Navigate to={paths.dashboard.creatorSetup.accounts} replace />
                            ),
                          },
                          {
                            path: "accounts",
                            handle: setupStep(CreatorSetupStep.ConnectAccounts),
                            lazy: () =>
                              import("@/pages/dashboard/creator-setup/accounts/ConnectAccountsPage"),
                            // The connect dialog, open over the page (see paths.connect).
                            children: [{ path: "connect/:platform" }],
                          },
                          {
                            path: "accounts/sync",
                            handle: setupStep(CreatorSetupStep.FirstSync),
                            lazy: () =>
                              import("@/pages/dashboard/creator-setup/accounts/FirstSyncPage"),
                          },
                          {
                            path: "profile/basics",
                            handle: setupStep(CreatorSetupStep.Basics),
                            lazy: () =>
                              import("@/pages/dashboard/creator-setup/profile/BasicsPage"),
                          },
                          {
                            path: "profile/content",
                            handle: setupStep(CreatorSetupStep.Content),
                            lazy: () =>
                              import("@/pages/dashboard/creator-setup/profile/ContentPage"),
                          },
                          {
                            path: "rates",
                            handle: setupStep(CreatorSetupStep.RatesAvailability),
                            lazy: () =>
                              import("@/pages/dashboard/creator-setup/rates/RatesAvailabilityPage"),
                          },
                          {
                            path: "values",
                            handle: setupStep(CreatorSetupStep.Values),
                            lazy: () => import("@/pages/dashboard/creator-setup/values/ValuesPage"),
                          },
                          {
                            path: "review",
                            handle: setupStep(CreatorSetupStep.Review),
                            lazy: () => import("@/pages/dashboard/creator-setup/review/ReviewPage"),
                          },
                        ],
                      },
                    ],
                  },
                  {
                    element: <RequireActiveRole role="BRAND" />,
                    children: [
                      {
                        // Brand setup (D01–D04). The layout loads the brand profile once.
                        path: "setup/brand",
                        lazy: () => import("@/pages/dashboard/brand-setup/BrandSetupLayout"),
                        children: [
                          {
                            index: true,
                            element: <Navigate to={paths.dashboard.brandSetup.accounts} replace />,
                          },
                          {
                            path: "accounts",
                            handle: brandStep(BrandSetupStep.ConnectAccounts),
                            lazy: () =>
                              import("@/pages/dashboard/brand-setup/accounts/BrandConnectAccountsPage"),
                            // The connect dialog and the brand OAuth redirect URI
                            // (…/setup/brand/accounts/connect/{platform}).
                            children: [{ path: "connect/:platform" }],
                          },
                          {
                            path: "accounts/found",
                            handle: brandStep(BrandSetupStep.WhatWeFound),
                            lazy: () =>
                              import("@/pages/dashboard/brand-setup/accounts/WhatWeFoundPage"),
                          },
                          {
                            path: "company",
                            handle: brandStep(BrandSetupStep.Company),
                            lazy: () => import("@/pages/dashboard/brand-setup/company/CompanyPage"),
                          },
                          {
                            path: "products",
                            handle: brandStep(BrandSetupStep.Products),
                            lazy: () =>
                              import("@/pages/dashboard/brand-setup/products/ProductsPage"),
                          },
                          {
                            path: "complete",
                            handle: brandStep(BrandSetupStep.Complete),
                            lazy: () =>
                              import("@/pages/dashboard/brand-setup/complete/ProfileCompletePage"),
                          },
                        ],
                      },
                      {
                        // New campaign (D07–D09).
                        lazy: () => import("@/pages/dashboard/campaign-setup/CampaignFlowLayout"),
                        children: [
                          {
                            path: "campaigns/new",
                            handle: campaignStep(CampaignStep.Describe),
                            lazy: () => import("@/pages/dashboard/campaign-setup/DescribePage"),
                          },
                          {
                            path: "campaigns/:id/describe",
                            handle: campaignStep(CampaignStep.Describe),
                            lazy: () => import("@/pages/dashboard/campaign-setup/DescribePage"),
                          },
                          {
                            path: "campaigns/:id/review",
                            handle: campaignStep(CampaignStep.CheckBrief),
                            lazy: () => import("@/pages/dashboard/campaign-setup/CheckBriefPage"),
                          },
                          {
                            path: "campaigns/:id/discovery",
                            handle: campaignStep(CampaignStep.Shortlist),
                            lazy: () => import("@/pages/dashboard/campaign-setup/ShortlistPage"),
                          },
                        ],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
      { path: "*", element: <Navigate to={paths.dashboard.home} replace /> },
    ],
  },
]);
