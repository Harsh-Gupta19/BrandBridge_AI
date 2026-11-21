import {
  Bell,
  Link2,
  LogOut,
  Palette,
  Shield,
  TriangleAlert,
  User,
  Users,
  type LucideIcon,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { signOut } from "@/features/auth/session";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import type { SocialAccount } from "@/services/Creators/types";
import { creatorService } from "@/services/Creators/creatorService";
import type { UserRole } from "@/services/Auth/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import styles from "./SettingsPage.module.scss";

type ProfileRole = Exclude<UserRole, "ADMIN">;

const SECTIONS: { id: string; labelKey: Parameters<typeof trans>[0]; icon: LucideIcon }[] = [
  { id: "settings-sign-in", labelKey: "settings.sections.signIn", icon: User },
  { id: "settings-roles", labelKey: "settings.sections.roles", icon: Users },
  { id: "settings-notifications", labelKey: "settings.sections.notifications", icon: Bell },
  { id: "settings-accounts", labelKey: "settings.sections.accounts", icon: Link2 },
  { id: "settings-appearance", labelKey: "settings.sections.appearance", icon: Palette },
  { id: "settings-privacy", labelKey: "settings.sections.privacy", icon: Shield },
  { id: "settings-danger", labelKey: "settings.sections.danger", icon: TriangleAlert },
];

/** What the settings page shows for one role's profile. */
interface RoleProfile {
  role: ProfileRole;
  name: string | null;
  status: string | null;
  score: number;
  threshold: number;
  accounts: SocialAccount[];
  manageTo: string;
  accountsTo: string;
}

// A07 · Account settings: sign-in, roles, connected accounts and theme. Only what the app can
// really do is actionable; the rest says it isn't available yet.
export function SettingsPage() {
  const user = useAuthStore((state) => state.user);
  const activeRole = useAuthStore((state) => state.activeRole);
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const roles = (user?.roles ?? []).filter((r): r is ProfileRole => r !== "ADMIN");
  const hasCreator = roles.includes("CREATOR");
  const hasBrand = roles.includes("BRAND");
  const creator = useApi((signal) => creatorService.getMine(signal), { immediate: hasCreator });
  const brand = useApi((signal) => brandService.getMine(signal), { immediate: hasBrand });

  // The side menu marks the section last picked; a link such as the bell's "Notification
  // settings" (…/settings#settings-notifications) opens the page on that section.
  const { hash } = useLocation();
  const [section, setSection] = useState(SECTIONS[0].id);
  const ready =
    Boolean(user) &&
    (!hasCreator || creator.response !== undefined || Boolean(creator.error)) &&
    (!hasBrand || brand.response !== undefined || Boolean(brand.error));
  useEffect(() => {
    const id = hash.replace("#", "");
    if (!ready || !SECTIONS.some((s) => s.id === id)) return;
    setSection(id);
    document.getElementById(id)?.scrollIntoView();
  }, [hash, ready]);

  const error = creator.error ?? brand.error;
  if (error)
    return (
      <ErrorScreen
        error={error}
        onRetry={() => {
          if (hasCreator) void creator.execute();
          if (hasBrand) void brand.execute();
        }}
      />
    );
  if (
    !user ||
    (hasCreator && creator.response === undefined) ||
    (hasBrand && brand.response === undefined)
  )
    return <PageLoader />;

  const profiles: RoleProfile[] = roles.map((role) => {
    if (role === "CREATOR") {
      const p = creator.data ?? null;
      return {
        role,
        name: p?.display_name ?? null,
        status: p?.status ?? null,
        score: p?.completeness.score ?? 0,
        threshold: p?.completeness.publish_threshold ?? 0.6,
        accounts: p?.social_accounts ?? [],
        manageTo: p ? paths.dashboard.myProfile : paths.dashboard.creatorSetup.root,
        accountsTo: paths.dashboard.creatorSetup.accounts,
      };
    }
    const p = brand.data ?? null;
    return {
      role,
      name: p?.brand_name ?? null,
      status: p?.status ?? null,
      score: p?.completeness.score ?? 0,
      threshold: p?.completeness.publish_threshold ?? 0.6,
      accounts: p?.social_accounts ?? [],
      manageTo: p ? paths.dashboard.brandSetup.company : paths.dashboard.brandSetup.root,
      accountsTo: paths.dashboard.brandSetup.accounts,
    };
  });

  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <Breadcrumb
          items={[
            { label: trans("settings.crumbHome"), to: paths.dashboard.home },
            { label: trans("settings.crumb"), to: paths.dashboard.settings },
            { label: trans("settings.crumbAccount") },
          ]}
        />
        <h1 className={common.pageTitle}>{trans("settings.title")}</h1>
        <p className={common.pageDescription}>{trans("settings.description")}</p>
      </header>

      <div className={styles.layout}>
        <nav className={styles.sideNav} aria-label={trans("settings.sectionsLabel")}>
          {SECTIONS.map(({ id, labelKey, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-current={section === id ? "true" : undefined}
              className={mergeClassProp(
                styles.sideLink,
                id === "settings-danger" && styles.sideLinkDanger,
                section === id && styles.sideLinkCurrent,
              )}
              onClick={() => {
                setSection(id);
                document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
              }}
            >
              <Icon className={common.iconSmall} aria-hidden />
              {trans(labelKey)}
            </button>
          ))}
          <p className={mergeClassProp(common.hint, styles.sideNote)}>
            {trans("settings.sideNote")}
          </p>
        </nav>

        <div className={styles.sections}>
          {/* ---- Sign-in ---- */}
          <Card id="settings-sign-in" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("settings.signIn.title")}</CardTitle>
              <CardDescription>{trans("settings.signIn.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.rows}>
              <SettingRow label={trans("settings.signIn.email")} value={user.email}>
                <Unavailable label={trans("settings.signIn.changeEmail")} />
              </SettingRow>
              <SettingRow
                label={trans("settings.signIn.password")}
                hint={trans("settings.signIn.passwordHint")}
              >
                <Unavailable label={trans("settings.signIn.changePassword")} />
              </SettingRow>
              <SettingRow
                label={trans("settings.signIn.sessions")}
                hint={trans("settings.signIn.sessionsHint")}
              >
                <Button variant="outline" size="sm" onClick={() => void signOut()}>
                  <LogOut data-icon="inline-start" />
                  {trans("settings.signIn.signOut")}
                </Button>
              </SettingRow>
            </CardContent>
          </Card>

          {/* ---- Roles ---- */}
          <Card id="settings-roles" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("settings.roles.title")}</CardTitle>
              <CardDescription>{trans("settings.roles.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.rows}>
              {profiles.length === 0 ? (
                <p className={common.mutedText}>{trans("settings.roles.noRoles")}</p>
              ) : (
                profiles.map((p) => (
                  <div key={p.role} className={styles.roleRow}>
                    <div className={styles.roleCell}>
                      <Badge
                        className={mergeClassProp(
                          styles.roleBadge,
                          p.role === "BRAND" ? styles.roleBadgeBrand : styles.roleBadgeCreator,
                        )}
                      >
                        {trans(`settings.roles.${p.role}`)}
                      </Badge>
                      {activeRole === p.role ? (
                        <Badge variant="outline">{trans("settings.roles.active")}</Badge>
                      ) : null}
                    </div>
                    <div className={styles.profileCell}>
                      <span className={styles.profileName}>
                        {p.name ?? trans("settings.roles.notStarted")}
                      </span>
                      {p.name ? (
                        <span className={common.hint}>
                          {p.status === "PUBLISHED"
                            ? trans("settings.roles.published")
                            : trans("settings.roles.draft")}
                        </span>
                      ) : null}
                    </div>
                    <div className={styles.completenessCell}>
                      <CompletenessBar
                        score={p.score}
                        threshold={p.threshold}
                        label={trans("settings.roles.completenessLabel")}
                        className={styles.completenessBar}
                      />
                      <span className={common.numeric}>{Math.round(p.score * 100)}%</span>
                    </div>
                    <div className={styles.roleActions}>
                      {roles.length > 1 && activeRole !== p.role ? (
                        <Button variant="ghost" size="sm" onClick={() => setActiveRole(p.role)}>
                          {trans("settings.roles.switchTo")}
                        </Button>
                      ) : null}
                      <Link
                        to={p.manageTo}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        {p.name ? trans("settings.roles.manage") : trans("settings.roles.setUp")}
                      </Link>
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          {/* ---- Notifications ---- */}
          <Card id="settings-notifications" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("settings.notifications.title")}
              </CardTitle>
              <CardDescription>{trans("settings.notifications.description")}</CardDescription>
            </CardHeader>
            <CardContent>
              <Link
                to={paths.dashboard.notifications}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                <Bell data-icon="inline-start" />
                {trans("settings.notifications.open")}
              </Link>
            </CardContent>
          </Card>

          {/* ---- Connected accounts ---- */}
          <Card id="settings-accounts" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("settings.accounts.title")}</CardTitle>
              <CardDescription>{trans("settings.accounts.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.rows}>
              {profiles.map((p) => (
                <div key={p.role} className={common.stackSmall}>
                  <div className={common.rowBetween}>
                    <span className={common.eyebrow}>{trans(`settings.roles.${p.role}`)}</span>
                    <Link to={p.accountsTo} className={common.link}>
                      {trans("settings.accounts.manage", {
                        role: trans(`settings.roles.${p.role}`).toLowerCase(),
                      })}
                    </Link>
                  </div>
                  {p.accounts.length === 0 ? (
                    <p className={common.hint}>{trans("settings.accounts.none")}</p>
                  ) : (
                    <ul className={styles.accounts}>
                      {p.accounts.map((a) => (
                        <li key={a.id} className={styles.account}>
                          <PlatformIcon platform={a.platform} labelled />
                          <span className={common.textColumn}>
                            <span className={styles.accountHandle}>@{a.handle}</span>
                            <span className={common.hint}>
                              {a.last_synced_at
                                ? trans("settings.accounts.lastSynced", {
                                    when: timeAgo(a.last_synced_at),
                                  })
                                : trans("settings.accounts.neverSynced")}
                            </span>
                          </span>
                          <Badge
                            variant="outline"
                            className={
                              a.status === "VERIFIED"
                                ? common.badgeSuccess
                                : a.status === "EXPIRED" || a.status === "FAILED"
                                  ? common.badgeDestructive
                                  : undefined
                            }
                          >
                            {trans(`settings.accounts.status.${a.status}`)}
                          </Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>

          {/* ---- Appearance ---- */}
          <Card id="settings-appearance" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("settings.appearance.title")}
              </CardTitle>
              <CardDescription>{trans("settings.appearance.description")}</CardDescription>
            </CardHeader>
            <CardContent className={common.row}>
              <span className={styles.rowLabel}>{trans("settings.appearance.theme")}</span>
              <ThemeToggle />
            </CardContent>
          </Card>

          {/* ---- Privacy & data (no backend yet) ---- */}
          <Card id="settings-privacy" className={styles.card}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>{trans("settings.privacy.title")}</CardTitle>
              <CardDescription>{trans("settings.privacy.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.rows}>
              <SettingRow label={trans("settings.privacy.shareNumbers")}>
                <NotAvailableBadge />
              </SettingRow>
              <SettingRow label={trans("settings.privacy.anonymised")}>
                <NotAvailableBadge />
              </SettingRow>
              <SettingRow label={trans("settings.privacy.responseTime")}>
                <NotAvailableBadge />
              </SettingRow>
              <SettingRow label={trans("settings.privacy.download")}>
                <Unavailable label={trans("settings.privacy.download")} />
              </SettingRow>
            </CardContent>
          </Card>

          {/* ---- Danger zone (no backend yet) ---- */}
          <Card id="settings-danger" className={mergeClassProp(styles.card, styles.dangerCard)}>
            <CardHeader>
              <CardTitle className={mergeClassProp(common.cardTitle, styles.dangerTitle)}>
                {trans("settings.danger.title")}
              </CardTitle>
              <CardDescription>{trans("settings.danger.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.rows}>
              <SettingRow
                label={trans("settings.danger.deactivate")}
                hint={trans("settings.danger.deactivateHint")}
              >
                <Unavailable label={trans("settings.danger.deactivate")} />
              </SettingRow>
              <SettingRow
                label={trans("settings.danger.delete")}
                hint={trans("settings.danger.deleteHint")}
              >
                <Unavailable label={trans("settings.danger.delete")} />
              </SettingRow>
            </CardContent>
          </Card>
        </div>
      </div>
    </section>
  );
}

// A label (with its value or a hint) on the left and its control on the right.
function SettingRow({
  label,
  value,
  hint,
  children,
}: {
  label: string;
  value?: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className={styles.settingRow}>
      <div className={common.textColumn}>
        <span className={styles.rowLabel}>{label}</span>
        {value ? <span className={styles.rowValue}>{value}</span> : null}
        {hint ? <span className={common.hint}>{hint}</span> : null}
      </div>
      <div className={styles.rowControl}>{children}</div>
    </div>
  );
}

// A control the mockup shows but the backend can't do yet: disabled, and says so.
function Unavailable({ label }: { label: string }) {
  return (
    <>
      <NotAvailableBadge />
      <Button variant="outline" size="sm" disabled>
        {label}
      </Button>
    </>
  );
}

function NotAvailableBadge() {
  return (
    <Badge variant="secondary" className={styles.unavailable}>
      {trans("settings.notAvailable")}
    </Badge>
  );
}

export { SettingsPage as Component };
