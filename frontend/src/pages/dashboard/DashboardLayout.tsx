import { NavLink, Outlet } from "react-router-dom";

import { dashboardNavItems, paths } from "@/app/paths";
import { BrandLogo } from "@/components/BrandLogo";
import { NavigationLoader } from "@/components/NavigationLoader";
import { signOut } from "@/features/auth/session";
import { useAuthStore } from "@/features/auth/authStore";
import { Button, buttonVariants } from "@/components/ui/button";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

import styles from "./DashboardLayout.module.scss";

export function DashboardLayout() {
  const user = useAuthStore((state) => state.user);
  return (
    <div className={cn(styles.root, "min-h-svh bg-muted/40")}>
      <NavigationLoader />
      <header className="flex flex-col gap-4 border-b bg-background px-5 py-4 md:flex-row md:items-center md:justify-between md:px-12">
        <NavLink to={paths.dashboard.home} className="w-fit">
          <BrandLogo />
        </NavLink>
        <nav className="flex flex-wrap gap-1" aria-label={trans("nav.label")}>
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
        <div className="flex items-center gap-3 text-sm">
          <span>{user?.email}</span>
          <Button variant="outline" onClick={() => void signOut()}>
            {trans("auth.signOut")}
          </Button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl px-5 py-12">
        <Outlet />
      </main>
    </div>
  );
}

export { DashboardLayout as Component };
