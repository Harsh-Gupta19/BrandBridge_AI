import { useAuthStore } from "@/features/auth/authStore";

import { BrandProfilePage } from "./brand/BrandProfilePage";
import { CreatorProfilePage } from "./creator/CreatorProfilePage";

// /dashboard/profile: B13 My profile for the creator role, D11 Brand profile for the brand role.
export function UserProfilePage() {
  const activeRole = useAuthStore((state) => state.activeRole);
  return activeRole === "BRAND" ? <BrandProfilePage /> : <CreatorProfilePage />;
}

export { UserProfilePage as Component };
