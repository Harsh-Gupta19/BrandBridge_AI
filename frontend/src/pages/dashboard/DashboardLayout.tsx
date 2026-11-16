import { Bell } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { dashboardNavItems, paths } from "@/app/paths";
import { BrandLogo } from "@/components/BrandLogo";
import { CommandPalette } from "@/components/CommandPalette";
import { NavigationLoader } from "@/components/NavigationLoader";
import { ThemeToggle } from "@/components/ThemeToggle";
import { signOut } from "@/features/auth/session";
import { useAuthStore } from "@/features/auth/authStore";
import { Button, buttonVariants } from "@/components/ui/button";
import { trans } from "@/i18n";

import styles from "./DashboardLayout.module.scss";

export function DashboardLayout() {
  const user = useAuthStore((state) => state.user);
  return (
    <div className={styles.root}>
      <NavigationLoader />
      <header className={styles.header}>
        <NavLink to={paths.dashboard.home} className={styles.logoLink}>
          <BrandLogo />
        </NavLink>
        <nav className={styles.nav} aria-label={trans("nav.label")}>
          {dashboardNavItems.map(({ to, labelKey, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                buttonVariants({ variant: isActive ? "secondary" : "ghost", size: "sm" })
              }
            >
              <Icon />
              {trans(labelKey)}
            </NavLink>
          ))}
        </nav>
        <CommandPalette className={styles.search} />
        <div className={styles.account}>
          <NavLink
            to={paths.dashboard.notifications}
            className={buttonVariants({ variant: "ghost", size: "icon" })}
            aria-label={trans("notifications.bell")}
          >
            <Bell aria-hidden />
          </NavLink>
          <span className={styles.email}>{user?.email}</span>
          <ThemeToggle />
          <Button variant="outline" onClick={() => void signOut()}>
            {trans("auth.signOut")}
          </Button>
        </div>
      </header>
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  );
}

export { DashboardLayout as Component };
