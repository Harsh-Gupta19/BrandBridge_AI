import { CircleDashed } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { navItemsFor, paths, roleForPath } from "@/app/paths";
import { BrandLogo } from "@/components/BrandLogo";
import { CommandPalette } from "@/components/CommandPalette";
import { NavigationLoader } from "@/components/NavigationLoader";
import { PageLoader } from "@/components/PageLoader";
import { RoleSwitcher } from "@/components/RoleSwitcher";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { useAuthStore } from "@/features/auth/authStore";
import { signOut } from "@/features/auth/session";
import { NotificationsBell } from "@/features/notifications/NotificationsBell";
import { useShellStatus } from "@/features/shell/useShellStatus";
import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./DashboardLayout.module.scss";

// The signed-in shell (v8): one fixed header in two rows, then the page.
// Row 1: logo and role switcher, the search box in the centre, bell, email and Sign out.
// Row 2: the menu of the role in use, with counts of what needs action, and the profile's
// setup progress at the right end until it is published.
export function DashboardLayout() {
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const { pathname } = useLocation();
  const role = activeRole ?? user?.roles[0] ?? null;
  const navItems = navItemsFor(role);
  const { profiles, inbox, refreshInbox } = useShellStatus();

  // A page that exists for one role only (opened by URL, link or reload) switches a dual-role
  // account to that role before the page renders, so its requests carry the right
  // X-Active-Role. Checked once per URL: switching role in the header is never undone here.
  const pageRole = roleForPath(pathname);
  const checkedPath = useRef<string | null>(null);
  const mustSwitch =
    checkedPath.current !== pathname &&
    pageRole !== null &&
    pageRole !== activeRole &&
    Boolean(user?.roles.includes(pageRole));
  useLayoutEffect(() => {
    checkedPath.current = pathname;
    if (mustSwitch && pageRole) setActiveRole(pageRole);
  }, [mustSwitch, pageRole, pathname, setActiveRole]);

  const profile = role === "CREATOR" || role === "BRAND" ? profiles[role] : undefined;
  const percent = Math.round((profile?.score ?? 0) * 100);

  return (
    <div className={styles.root} data-role={role ?? undefined}>
      <NavigationLoader />
      <header className={styles.header}>
        <div className={styles.topRow}>
          <div className={styles.identity}>
            <Link to={paths.dashboard.home} className={styles.logoLink}>
              <BrandLogo />
            </Link>
            <RoleSwitcher profiles={profiles} />
          </div>
          <CommandPalette className={styles.search} />
          <div className={styles.account}>
            <NotificationsBell inbox={inbox} onOpen={() => refreshInbox(15_000)} />
            <span className={styles.email}>{user?.email}</span>
            <ThemeToggle />
            <Button variant="outline" onClick={() => void signOut()}>
              {trans("auth.signOut")}
            </Button>
          </div>
        </div>
        <div className={styles.navRow}>
          <nav className={styles.nav} aria-label={trans("nav.label")}>
            {navItems.map(({ to, labelKey, icon: Icon, isActive, badge }) => {
              const current = isActive(pathname);
              const count = badge ? (inbox?.counts[badge] ?? 0) : 0;
              // A plain Link: a section spans several URLs, so `isActive` decides, not the router.
              return (
                <Link
                  key={labelKey}
                  to={to}
                  aria-current={current ? "page" : undefined}
                  className={mergeClassProp(
                    buttonVariants({ variant: current ? "secondary" : "ghost" }),
                    styles.navItem,
                  )}
                >
                  <Icon aria-hidden />
                  {trans(labelKey)}
                  {count > 0 ? (
                    <Badge className={styles.navBadge}>
                      <span aria-hidden>{count}</span>
                      <span className={common.srOnly}>
                        {trans("shell.needAction", { count })}
                      </span>
                    </Badge>
                  ) : null}
                </Link>
              );
            })}
          </nav>
          {profile?.known && !profile.published ? (
            <Link
              to={paths.dashboard.home}
              className={styles.setupPill}
              title={
                profile.started && profile.score >= profile.threshold
                  ? trans("shell.setupReadyTitle")
                  : trans("shell.setupTitle")
              }
            >
              <CircleDashed className={common.iconSmall} aria-hidden />
              {profile.started
                ? trans("shell.setupProgress", { percent })
                : trans("shell.setupStart")}
            </Link>
          ) : null}
        </div>
      </header>
      <main className={styles.main}>{mustSwitch ? <PageLoader /> : <Outlet />}</main>
    </div>
  );
}

export { DashboardLayout as Component };
