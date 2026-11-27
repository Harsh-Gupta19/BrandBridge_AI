import { Check, ChevronsUpDown, LogOut, Settings, UserPlus } from "lucide-react";

import { paths } from "@/app/paths";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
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
import { signOut, switchActiveRole } from "@/features/auth/session";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import type { RoleProfileSummary, SelfServiceRole } from "@/services/Auth/types";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { profileLine, profileName } from "./profileLine";

import styles from "./RoleSwitcher.module.scss";

const SWITCHABLE: SelfServiceRole[] = ["CREATOR", "BRAND"];

/**
 * The header role menu (v9 A03): one row per profile with its progress and a check on the active
 * one; Account settings and Add another role are shown but not available yet; Sign out.
 * Picking another role switches it (stored on the server) and opens that role's home.
 */
export function RoleSwitcher() {
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const summaries = useAuthStore((state) => state.profiles);
  const { navigateTo } = useAppNavigate();

  if (!user || !activeRole) return null;

  // Until GET /auth/me answers, show the held roles with what the token already says.
  const profiles: RoleProfileSummary[] = summaries.length
    ? summaries
    : SWITCHABLE.filter((role) => user.roles.includes(role)).map((role) => ({
        role,
        profile_id: null,
        display_name: null,
        initials: user.email.slice(0, 1).toUpperCase(),
        status: null,
        completeness: 0,
        publish_threshold: 0.6,
        setup_step: null,
      }));
  const active = profiles.find((profile) => profile.role === activeRole);
  const roleName = trans(`nav.roles.${activeRole}`);
  const bothHeld = SWITCHABLE.every((role) => user.roles.includes(role));

  const pick = (role: SelfServiceRole) => {
    if (role === activeRole) return;
    void switchActiveRole(role);
    navigateTo(paths.dashboard.home);
  };

  return (
    <DropdownMenu>
      {/* Styled as a button rather than wrapping <Button>: Radix needs a ref to place the menu. */}
      <DropdownMenuTrigger
        className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.trigger)}
        aria-label={trans("roleSwitcher.menuLabel", { role: roleName })}
      >
        <span className={styles.dot} aria-hidden />
        <span className={styles.triggerText}>
          {active?.display_name
            ? trans("roleSwitcher.trigger", { role: roleName, name: active.display_name })
            : roleName}
        </span>
        <ChevronsUpDown aria-hidden className={styles.chevron} />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className={styles.menu}>
        <DropdownMenuLabel className={styles.title}>{trans("roleSwitcher.title")}</DropdownMenuLabel>
        {profiles.map((profile) => {
          const isActive = profile.role === activeRole;
          return (
            <DropdownMenuItem
              key={profile.role}
              className={mergeClassProp(styles.profile, isActive && styles.profileActive)}
              onSelect={() => pick(profile.role)}
              aria-current={isActive ? "true" : undefined}
            >
              <Avatar className={styles.avatar}>
                <AvatarFallback
                  className={profile.role === "BRAND" ? styles.avatarBrand : styles.avatarCreator}
                >
                  {profile.initials}
                </AvatarFallback>
              </Avatar>
              <span className={styles.profileText}>
                <span className={styles.profileName}>{profileName(profile)}</span>
                <span className={styles.profileLine}>{profileLine(profile)}</span>
              </span>
              {isActive && (
                <Check className={styles.check} aria-label={trans("roleSwitcher.activeMark")} />
              )}
            </DropdownMenuItem>
          );
        })}
        <DropdownMenuSeparator />
        {/* Not available yet (D5): shown greyed, not clickable. */}
        <DropdownMenuItem disabled>
          <Settings aria-hidden />
          {trans("roleSwitcher.accountSettings")}
        </DropdownMenuItem>
        <DropdownMenuItem disabled className={styles.addRole}>
          <UserPlus aria-hidden />
          {trans("roleSwitcher.addRole")}
          {bothHeld && <span className={styles.hint}>{trans("roleSwitcher.bothHeld")}</span>}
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
