import { Check, ChevronsUpDown, LogOut, Settings, UserPlus } from "lucide-react";

import { paths } from "@/app/paths";
import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAuthStore } from "@/features/auth/authStore";
import { signOut } from "@/features/auth/session";
import type { ProfileRole, RoleProfileSummary } from "@/features/shell/useShellStatus";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./RoleSwitcher.module.scss";

const roleLabel = (role: ProfileRole) => trans(`shell.role.${role}`);

/** "Taj Hotels" -> "TH", "Kabita" -> "KA". */
function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? words[0]?.[1] ?? "")).toUpperCase();
}

/** "BRAND · active · 45% set up": the line under a profile in the menu. */
function roleLine(role: ProfileRole, isCurrent: boolean, profile?: RoleProfileSummary): string {
  const parts = [role as string];
  if (isCurrent) parts.push(trans("shell.roleLine.active"));
  if (profile?.known) {
    if (!profile.started) parts.push(trans("shell.roleLine.notStarted"));
    else if (profile.published) parts.push(trans("shell.roleLine.published"));
    else
      parts.push(trans("shell.roleLine.setUp", { percent: Math.round(profile.score * 100) }));
  }
  return parts.join(" · ");
}

interface RoleSwitcherProps {
  /** Each held role's profile, from the shell. A role missing here shows its name only. */
  profiles?: Partial<Record<ProfileRole, RoleProfileSummary>>;
}

// The role switcher beside the logo (v8 shell, row 1 left). Switching changes the menu, the
// accent and what every list is scoped to, with no second sign-in. Account settings and
// Sign out live here too.
export function RoleSwitcher({ profiles = {} }: RoleSwitcherProps) {
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const { navigateTo } = useAppNavigate();

  const roles = (user?.roles ?? []).filter(
    (role): role is ProfileRole => role === "CREATOR" || role === "BRAND",
  );
  const current = activeRole === "CREATOR" || activeRole === "BRAND" ? activeRole : roles[0];
  if (!current) return null;

  const switchTo = (role: ProfileRole) => {
    if (role === current) return;
    setActiveRole(role);
    // The page on screen may not exist for the other role, so start from its home.
    navigateTo(paths.dashboard.home);
  };

  // The mockup names the brand in the label ("Brand · Aurum Foods"); the creator side is "Creator".
  const brandName = current === "BRAND" ? profiles.BRAND?.name : null;
  const label = brandName
    ? trans("shell.roleWithName", { role: roleLabel(current), name: brandName })
    : roleLabel(current);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className={mergeClassProp(
          buttonVariants({ variant: "outline", size: "sm" }),
          styles.trigger,
        )}
        aria-label={trans("shell.roleMenu")}
      >
        <span
          className={mergeClassProp(styles.dot, current === "CREATOR" && styles.dotCreator)}
          aria-hidden
        />
        <span className={styles.label}>{label}</span>
        <ChevronsUpDown className={styles.chevron} aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className={styles.menu}>
        <DropdownMenuLabel>{trans("shell.switchRole")}</DropdownMenuLabel>
        {roles.map((role) => {
          const profile = profiles[role];
          const name = profile?.name ?? roleLabel(role);
          return (
            <DropdownMenuItem
              key={role}
              className={mergeClassProp(styles.roleItem, role === current && styles.roleItemCurrent)}
              onSelect={() => switchTo(role)}
            >
              <span
                className={mergeClassProp(styles.avatar, role === "CREATOR" && styles.avatarCreator)}
                aria-hidden
              >
                {initials(name)}
              </span>
              <span className={styles.roleText}>
                <span className={styles.roleName}>{name}</span>
                <span className={styles.roleLine}>
                  {roleLine(role, role === current, profile)}
                </span>
              </span>
              {role === current ? <Check className={styles.currentMark} aria-hidden /> : null}
            </DropdownMenuItem>
          );
        })}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigateTo(paths.dashboard.settings)}>
          <Settings aria-hidden />
          {trans("shell.accountSettings")}
        </DropdownMenuItem>
        {/* No API adds a role to an existing account yet, so this only reports the state. */}
        <DropdownMenuItem disabled>
          <UserPlus aria-hidden />
          {trans("shell.addRole")}
          <span className={styles.itemNote}>
            {roles.length > 1 ? trans("shell.bothHeld") : trans("shell.addRoleUnavailable")}
          </span>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void signOut()}>
          <LogOut aria-hidden />
          {trans("auth.signOut")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
