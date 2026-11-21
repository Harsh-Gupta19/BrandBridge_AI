import { Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { PageLoader } from "@/components/PageLoader";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { brandService } from "@/services/Brands/brandService";
import { creatorService } from "@/services/Creators/creatorService";
import type { UserRole } from "@/services/Auth/types";

import { HomePage } from "./HomePage";

// Home for one role (v8): the setup hub (A03) until that role's profile is published, then the
// role's own home: Creator home (B10) or Brand home (D05).
function HomeFor({ role }: { role: UserRole | null }) {
  const creator = useApi(creatorService.getMine, { immediate: role === "CREATOR" });
  const brand = useApi(brandService.getMine, { immediate: role === "BRAND" });
  const profile = role === "CREATOR" ? creator : role === "BRAND" ? brand : null;

  // A failed read is not a reason to hide the hub: it shows the error with a retry.
  if (!profile || profile.error) return <HomePage />;
  if (profile.response === undefined) return <PageLoader />;
  // "Published" is the profile's status (Data Dictionary v1.2: publishing sets status,
  // published_at and is_discoverable together; published_at is only the date).
  if (profile.data?.status === "PUBLISHED") {
    return (
      <Navigate
        to={role === "CREATOR" ? paths.dashboard.creatorPortal : paths.dashboard.brandPortal}
        replace
      />
    );
  }
  return <HomePage />;
}

export function HomeRoute() {
  const role = useAuthStore((state) => state.activeRole);
  // Keyed by role, so switching role on this page reads the other profile.
  return <HomeFor key={role ?? "none"} role={role} />;
}

export { HomeRoute as Component };
