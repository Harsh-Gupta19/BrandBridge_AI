import { Navigate, createBrowserRouter } from "react-router-dom";

import { RouteErrorScreen, RouteErrorScreenFullPage } from "@/components/ErrorScreen";

import { AnonymousOnly, RequireAuth } from "@/features/auth/RouteGuards";
import type { BrandSetupRouteHandle } from "@/pages/dashboard/brand-setup/BrandSetupLayout";
import type { CampaignRouteHandle } from "@/pages/dashboard/campaign-setup/CampaignFlowLayout";
import type { SetupRouteHandle } from "@/pages/dashboard/creator-setup/CreatorSetupLayout";
import { BrandSetupStep } from "@/services/Brands/types";
import { CampaignStep } from "@/services/Campaigns/types";
import { CreatorSetupStep } from "@/services/Creators/types";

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
                  { path: "home", lazy: () => import("@/pages/dashboard/home/HomeRoute") },
                  {
                    element: <RequireAuth roles={["CREATOR"]} />,
                    children: [
                      {
                        path: "opportunities",
                        lazy: () => import("@/pages/dashboard/search/OpportunitiesPage"),
                      },
                    ],
                  },
                  {
                    path: "profile",
                    lazy: () => import("@/pages/dashboard/profile/UserProfilePage"),
                  },
                  {
                    // Brand pages: the campaign list, a campaign and its discovery pages, and
                    // "Discover". A creator-only account is sent Home instead of meeting a 403.
                    element: <RequireAuth roles={["BRAND"]} />,
                    children: [
                      {
                        path: "campaigns",
                        lazy: () => import("@/pages/dashboard/campaigns/CampaignsPage"),
                      },
                      {
                        path: "campaigns/:id",
                        lazy: () => import("@/pages/dashboard/campaigns/CampaignDetailPage"),
                      },
                      {
                        path: "campaigns/:id/recommendations",
                        lazy: () =>
                          import("@/pages/dashboard/campaigns/discovery/CampaignRecommendationsPage"),
                      },
                      {
                        path: "campaigns/:id/recommendations/:creatorId",
                        lazy: () => import("@/pages/dashboard/campaigns/discovery/WhyCreatorPage"),
                      },
                      {
                        path: "campaigns/:id/invite",
                        lazy: () => import("@/pages/dashboard/campaigns/discovery/InvitePage"),
                      },
                      {
                        path: "campaigns/:id/results",
                        lazy: () => import("@/pages/dashboard/campaigns/results/CampaignResultsPage"),
                      },
                      {
                        path: "campaigns/:id/approve",
                        lazy: () => import("@/pages/dashboard/campaigns/discovery/ApprovalPage"),
                      },
                      {
                        path: "campaigns/:id/excluded",
                        lazy: () =>
                          import("@/pages/dashboard/campaigns/discovery/ExcludedCreatorsPage"),
                      },
                      {
                        path: "recommendations",
                        lazy: () => import("@/pages/dashboard/recommendations/RecommendationsPage"),
                      },
                    ],
                  },
                  {
                    path: "creators",
                    lazy: () => import("@/pages/dashboard/creators/CreatorsPage"),
                  },
                  {
                    path: "creators/:id",
                    lazy: () => import("@/pages/dashboard/creators/CreatorProfilePage"),
                  },
                  {
                    path: "proposals",
                    lazy: () => import("@/pages/dashboard/proposals/ProposalsPage"),
                  },
                  {
                    path: "proposals/:id",
                    lazy: () => import("@/pages/dashboard/proposals/ProposalDetailPage"),
                  },
                  {
                    path: "collaborations",
                    lazy: () => import("@/pages/dashboard/collaborations/CollaborationsPage"),
                  },
                  {
                    path: "search",
                    lazy: () => import("@/pages/dashboard/search/SearchPage"),
                  },
                  {
                    path: "wall",
                    lazy: () => import("@/pages/dashboard/wall/WallPage"),
                  },
                  {
                    path: "wall/me",
                    lazy: () => import("@/pages/dashboard/wall/MyActivityPage"),
                  },
                  {
                    path: "wall/:id",
                    lazy: () => import("@/pages/dashboard/wall/WallThreadPage"),
                  },
                  {
                    path: "collaborations/:id",
                    lazy: () => import("@/pages/dashboard/collaborations/CollaborationDetailPage"),
                  },
                  {
                    path: "notifications",
                    lazy: () => import("@/pages/dashboard/notifications/NotificationsPage"),
                  },
                  {
                    path: "settings",
                    lazy: () => import("@/pages/dashboard/settings/SettingsPage"),
                  },
                  {
                    // Dev tool: categories from the embeddings (needs ENABLE_ML_PROBES on the API).
                    path: "dev/category-probe",
                    lazy: () => import("@/pages/dashboard/dev/CategoryProbePage"),
                  },
                  {
                    element: <RequireAuth roles={["CREATOR"]} />,
                    children: [
                      {
                        path: "creator-portal",
                        lazy: () => import("@/pages/dashboard/creator-portal/CreatorPortalPage"),
                      },
                      {
                        path: "creator-portal/opportunities",
                        lazy: () => import("@/pages/dashboard/creator-portal/OpportunitiesPage"),
                      },
                      {
                        path: "creator-portal/opportunities/:id",
                        lazy: () =>
                          import("@/pages/dashboard/creator-portal/OpportunityDetailPage"),
                      },
                      {
                        path: "creator-portal/opportunities/:id/apply",
                        lazy: () => import("@/pages/dashboard/creator-portal/ApplyPage"),
                      },
                      {
                        path: "creator-portal/opportunities/:id/knowledge",
                        lazy: () => import("@/pages/dashboard/creator-portal/KnowledgePage"),
                      },
                      {
                        path: "creator-portal/brands/:id",
                        lazy: () => import("@/pages/dashboard/creator-portal/BrandViewPage"),
                      },
                      {
                        path: "creator-portal/knowledge",
                        lazy: () => import("@/pages/dashboard/creator-portal/KnowledgeIndexPage"),
                      },
                      {
                        path: "creator-portal/profile",
                        lazy: () => import("@/pages/dashboard/creator-portal/MyProfilePage"),
                      },
                      {
                        path: "creator-portal/availability",
                        lazy: () => import("@/pages/dashboard/creator-portal/AvailabilityPage"),
                      },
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
                    element: <RequireAuth roles={["BRAND"]} />,
                    children: [
                      {
                        // D05 · Brand home.
                        path: "brand-portal",
                        lazy: () => import("@/pages/dashboard/brand-portal/BrandPortalPage"),
                      },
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
