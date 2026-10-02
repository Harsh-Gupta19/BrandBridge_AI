import { Navigate, createBrowserRouter } from "react-router-dom";

import { RouteErrorScreen, RouteErrorScreenFullPage } from "@/components/ErrorScreen";

import { AnonymousOnly, RequireAuth } from "@/features/auth/RouteGuards";

import { paths } from "./paths";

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
                    path: "profile",
                    lazy: () => import("@/pages/dashboard/profile/UserProfilePage"),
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
                    path: "proposals",
                    lazy: () => import("@/pages/dashboard/proposals/ProposalsPage"),
                  },
                  {
                    element: <RequireAuth roles={["CREATOR"]} />,
                    children: [
                      {
                        path: "creator-portal",
                        lazy: () => import("@/pages/dashboard/creator-portal/CreatorPortalPage"),
                      },
                    ],
                  },
                  {
                    element: <RequireAuth roles={["BRAND"]} />,
                    children: [
                      {
                        path: "brand-portal",
                        lazy: () => import("@/pages/dashboard/brand-portal/BrandPortalPage"),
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
