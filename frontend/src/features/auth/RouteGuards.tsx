import { Navigate, Outlet, useLocation } from "react-router-dom";

import { paths } from "@/app/paths";
import { PageLoader } from "@/components/PageLoader";
import { RoleRequired } from "@/components/RoleRequired";
import type { UserRole } from "@/services/Auth/types";

import { useAuthStore } from "./authStore";
import { homePathFor } from "./homePath";

interface RequireAuthProps {
  /** When set, the user needs at least one of these roles. */
  roles?: UserRole[];
}

/** Wraps routes that need a signed-in user. Anonymous users go to login and come back after. */
export const RequireAuth = ({ roles }: RequireAuthProps) => {
  const status = useAuthStore((state) => state.status);
  const user = useAuthStore((state) => state.user);
  const location = useLocation();

  // Decide nothing while the stored session is being checked, or a signed-in user
  // sees a flash of /login on refresh.
  if (status === "loading") return <PageLoader fullPage />;

  if (status === "anonymous" || !user) {
    return <Navigate to={paths.login} replace state={{ from: location }} />;
  }

  // Signed in, but the account lacks the role: explain rather than bounce to home.
  if (roles && !roles.some((role) => user.roles.includes(role))) {
    return <RoleRequired role={roles[0]} email={user.email} />;
  }

  return <Outlet />;
};

/** Wraps login / register / reset. A signed-in user is sent to their home instead. */
export const AnonymousOnly = () => {
  const status = useAuthStore((state) => state.status);

  if (status === "loading") return <PageLoader fullPage />;
  if (status === "authenticated") return <Navigate to={homePathFor()} replace />;
  return <Outlet />;
};
