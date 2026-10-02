import { paths } from "@/app/paths";
import type { AuthUser, UserRole } from "@/services/Auth/types";

const roleHome: Partial<Record<UserRole, string>> = {
  CREATOR: paths.dashboard.creatorPortal,
  BRAND: paths.dashboard.brandPortal,
};

/** Where a user lands after signing in when no earlier page asked for them. */
export function homePathFor(user: AuthUser | null, activeRole?: UserRole | null) {
  const role = activeRole ?? user?.roles[0];
  return (role && roleHome[role]) ?? paths.dashboard.home;
}
