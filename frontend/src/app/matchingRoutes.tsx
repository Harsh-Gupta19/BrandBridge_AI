import type { RouteObject } from "react-router-dom";

import { RequireActiveRole } from "@/features/auth/RouteGuards";
import { isMatchingV2Enabled } from "@/features/matching/flags";

/** Matching v3.1 screens. With VITE_MATCHING_V2_ENABLED off they do not exist (404), so the app
 * is exactly as before. */
export function matchingRoutes(enabled: boolean = isMatchingV2Enabled()): RouteObject[] {
  if (!enabled) return [];
  return [
    {
      element: <RequireActiveRole role="BRAND" />,
      children: [
        { path: "discover", lazy: () => import("@/pages/dashboard/matching/DiscoverPage") },
        {
          path: "campaigns/:id/recommendations",
          lazy: () => import("@/pages/dashboard/matching/CampaignRecommendationsPage"),
        },
        {
          path: "campaigns/:id/creators/:creatorId",
          lazy: () => import("@/pages/dashboard/matching/CreatorBrandViewPage"),
        },
        {
          path: "campaigns/:id/exclusions",
          lazy: () => import("@/pages/dashboard/matching/CampaignExclusionsPage"),
        },
        {
          // E05 Invite the shortlist (?creators=id,id).
          path: "campaigns/:id/invite",
          lazy: () => import("@/pages/dashboard/matching/InvitePage"),
        },
      ],
    },
    {
      // E02 for the campaign's brand, B12 for the creator: the API shapes the answer.
      path: "matches/:campaignId/:creatorId",
      lazy: () => import("@/pages/dashboard/matching/MatchPage"),
    },
    { path: "brands/:id", lazy: () => import("@/pages/dashboard/matching/BrandPublicPage") },
  ];
}
