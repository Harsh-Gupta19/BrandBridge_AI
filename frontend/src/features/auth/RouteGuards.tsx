import { Repeat } from "lucide-react";
import { useState } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { paths } from "@/app/paths";
import { PageLoader } from "@/components/PageLoader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import type { SelfServiceRole, UserRole } from "@/services/Auth/types";
import common from "@/common.module.scss";

import { useAuthStore } from "./authStore";
import { homePathFor } from "./homePath";
import { switchActiveRole } from "./session";

import styles from "./RouteGuards.module.scss";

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

  if (roles && !roles.some((role) => user.roles.includes(role))) {
    return <Navigate to={paths.dashboard.home} replace />;
  }

  return <Outlet />;
};

interface RequireActiveRoleProps {
  /** The role whose pages these are. */
  role: SelfServiceRole;
}

/**
 * Wraps one role's pages (inside RequireAuth). Holding the role is not enough: it must be the
 * active one. A user who holds it but works in the other role gets a card offering a one-click
 * switch; the URL stays, so the page opens right after. A user without the role goes home.
 */
export const RequireActiveRole = ({ role }: RequireActiveRoleProps) => {
  const status = useAuthStore((state) => state.status);
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const location = useLocation();
  const [switching, setSwitching] = useState(false);

  if (status === "loading") return <PageLoader fullPage />;
  if (status === "anonymous" || !user) {
    return <Navigate to={paths.login} replace state={{ from: location }} />;
  }
  if (!user.roles.includes(role)) return <Navigate to={paths.dashboard.home} replace />;
  if (activeRole === role) return <Outlet />;

  const roleNoun = trans(`roleSwitcher.roleNoun.${role}`);
  const current =
    activeRole === "CREATOR" || activeRole === "BRAND"
      ? trans(`roleSwitcher.roleNoun.${activeRole}`)
      : trans(`nav.roles.${activeRole ?? "ADMIN"}`);
  const switchHere = async () => {
    setSwitching(true);
    await switchActiveRole(role);
    setSwitching(false);
  };

  return (
    <div className={styles.root}>
      <Card className={styles.card}>
        <CardHeader>
          <CardTitle className={common.cardTitleWithIcon}>
            <Repeat aria-hidden className={common.iconMuted} />
            <h1>{trans("roleSwitcher.guardTitle", { role: roleNoun })}</h1>
          </CardTitle>
          <CardDescription>{trans("roleSwitcher.guardBody", { current })}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button type="button" disabled={switching} onClick={() => void switchHere()}>
            {switching && <Spinner aria-hidden />}
            {trans("roleSwitcher.guardAction", { role: trans(`nav.roles.${role}`) })}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
};

/** Wraps login / register / reset. A signed-in user is sent to their home instead. */
export const AnonymousOnly = () => {
  const status = useAuthStore((state) => state.status);

  if (status === "loading") return <PageLoader fullPage />;
  if (status === "authenticated") return <Navigate to={homePathFor()} replace />;
  return <Outlet />;
};
