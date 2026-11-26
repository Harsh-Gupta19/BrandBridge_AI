import { Search } from "lucide-react";
import { type FormEvent, useEffect } from "react";
import { NavLink, Outlet, useSearchParams } from "react-router-dom";

import { dashboardNavItems, paths } from "@/app/paths";
import { BrandLogo } from "@/components/BrandLogo";
import { NavigationLoader } from "@/components/NavigationLoader";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Kbd } from "@/components/ui/kbd";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAuthStore } from "@/features/auth/authStore";
import { signOut } from "@/features/auth/session";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import type { UserRole } from "@/services/Auth/types";

import styles from "./DashboardLayout.module.scss";

const SEARCH_ID = "header-search";

/** The signed-in shell (v9): logo, role, search and the account on the first row; the role's
 * tabs on the second. */
export function DashboardLayout() {
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const role = activeRole ?? user?.roles[0] ?? null;
  const { navigateTo } = useAppNavigate();
  const [params] = useSearchParams();

  // ⌘K / Ctrl+K focuses the header search, as the design shows.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        document.getElementById(SEARCH_ID)?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const q = String(new FormData(event.currentTarget).get("q") ?? "").trim();
    navigateTo(q ? `${paths.dashboard.search}?q=${encodeURIComponent(q)}` : paths.dashboard.search);
  };

  const switchRole = (next: string) => {
    setActiveRole(next as UserRole);
    navigateTo(paths.dashboard.home);
  };

  return (
    <div className={styles.root}>
      <NavigationLoader />
      <header className={styles.header}>
        <div className={styles.topRow}>
          <NavLink to={paths.dashboard.home} className={styles.logoLink}>
            <BrandLogo />
          </NavLink>
          {role && (user?.roles.length ?? 0) > 1 ? (
            <Select value={role} onValueChange={switchRole}>
              <SelectTrigger className={styles.role} aria-label={trans("nav.roleLabel")}>
                <span className={styles.roleDot} aria-hidden />
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {user?.roles.map((value) => (
                  <SelectItem key={value} value={value}>
                    {trans(`nav.roles.${value}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            role && (
              <span className={styles.roleStatic}>
                <span className={styles.roleDot} aria-hidden />
                {trans(`nav.roles.${role}`)}
              </span>
            )
          )}
          <form role="search" className={styles.search} onSubmit={submit}>
            <Search aria-hidden className={styles.searchIcon} />
            <Input
              id={SEARCH_ID}
              name="q"
              defaultValue={params.get("q") ?? ""}
              placeholder={trans("nav.searchPlaceholder")}
              aria-label={trans("nav.searchLabel")}
              className={styles.searchInput}
            />
            <Kbd className={styles.kbd}>⌘K</Kbd>
          </form>
          <div className={styles.account}>
            <span className={styles.email}>{user?.email}</span>
            <ThemeToggle />
            <Button variant="outline" onClick={() => void signOut()}>
              {trans("auth.signOut")}
            </Button>
          </div>
        </div>
        <nav className={styles.nav} aria-label={trans("nav.label")}>
          {dashboardNavItems
            .filter(({ roles, enabled }) => (!enabled || enabled()) && (!roles || (role !== null && roles.includes(role))))
            .map(({ to, labelKey, icon: Icon }) => (
              <NavLink
                key={`${to}-${labelKey}`}
                to={to}
                className={({ isActive }) => buttonVariants({ variant: isActive ? "secondary" : "ghost", size: "sm" })}
              >
                <Icon />
                {trans(labelKey)}
              </NavLink>
            ))}
        </nav>
      </header>
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  );
}

export { DashboardLayout as Component };
