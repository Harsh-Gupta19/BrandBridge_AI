import { useCallback, useEffect, useMemo, useRef } from "react";
import { useLocation } from "react-router-dom";

import { paths } from "@/app/paths";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { brandService } from "@/services/Brands/brandService";
import { creatorService } from "@/services/Creators/creatorService";
import { notificationService } from "@/services/Notifications/notificationService";
import type { Notifications } from "@/services/Notifications/types";

import { useShellStore } from "./shellStore";

export type ProfileRole = "CREATOR" | "BRAND";

/** What the header needs to know about one role's profile. */
export interface RoleProfileSummary {
  role: ProfileRole;
  /** False while the profile is loading or when its read failed: show nothing rather than guess. */
  known: boolean;
  /** A profile row exists (setup was at least opened). */
  started: boolean;
  /** The profile's id, once it exists. */
  id: string | null;
  name: string | null;
  /** 0–1, computed by the server. */
  score: number;
  /** 0–1, the completeness publishing needs. */
  threshold: number;
  published: boolean;
}

export interface ShellStatus {
  profiles: Partial<Record<ProfileRole, RoleProfileSummary>>;
  /** The inbox of the role in use; undefined until it has loaded for that role. */
  inbox: Notifications | undefined;
  /** Reads the inbox again unless it was read less than `maxAgeMs` ago. */
  refreshInbox: (maxAgeMs?: number) => void;
}

// The header must stay cheap: nothing here runs on every navigation.
const MAX_AGE_MS = 60_000;

const underSetup = (pathname: string) =>
  pathname.startsWith(`${paths.dashboard.creatorSetup.root}/`) ||
  pathname.startsWith(`${paths.dashboard.brandSetup.root}/`) ||
  pathname === paths.dashboard.creatorSetup.root ||
  pathname === paths.dashboard.brandSetup.root;

/**
 * Data behind the header (v8 shell): each held role's profile (name, completeness, published)
 * for the role switcher and the setup-progress pill, and the active role's inbox for the bell's
 * dot and the menu badges.
 *
 * When it calls the API:
 * - profiles: once per held role; again only while the active role's profile is unpublished,
 *   when the user moves in or out of a setup page or the last read is over a minute old;
 * - inbox (`GET /notifications`): on load, on a role switch, and on a navigation when the last
 *   read is over a minute old. The bell asks for a fresh read when it is opened.
 */
export function useShellStatus(): ShellStatus {
  const user = useAuthStore((state) => state.user);
  const role = useAuthStore((state) => state.activeRole);
  const { pathname } = useLocation();
  const hasCreator = Boolean(user?.roles.includes("CREATOR"));
  const hasBrand = Boolean(user?.roles.includes("BRAND"));

  const creator = useApi(creatorService.getMine);
  const brand = useApi(brandService.getMine);
  const inbox = useApi(notificationService.list);
  const loadCreator = creator.execute;
  const loadBrand = brand.execute;
  const loadInbox = inbox.execute;

  const creatorPublished = creator.data?.status === "PUBLISHED";
  const brandPublished = brand.data?.status === "PUBLISHED";

  const stamps = useRef({
    creator: 0,
    brand: 0,
    inbox: 0,
    inboxRole: null as string | null,
    path: pathname,
    creatorPublished,
    brandPublished,
  });
  stamps.current.creatorPublished = creatorPublished;
  stamps.current.brandPublished = brandPublished;

  useEffect(() => {
    const s = stamps.current;
    const now = Date.now();
    const setupMove = underSetup(pathname) || underSetup(s.path);
    s.path = pathname;
    const due = (at: number) => now - at > MAX_AGE_MS;

    if (
      hasCreator &&
      (s.creator === 0 ||
        (role === "CREATOR" && !s.creatorPublished && (setupMove || due(s.creator))))
    ) {
      s.creator = now;
      void loadCreator();
    }
    if (
      hasBrand &&
      (s.brand === 0 || (role === "BRAND" && !s.brandPublished && (setupMove || due(s.brand))))
    ) {
      s.brand = now;
      void loadBrand();
    }
    if (role && (s.inboxRole !== role || due(s.inbox))) {
      s.inbox = now;
      s.inboxRole = role;
      void loadInbox();
    }
  }, [hasBrand, hasCreator, loadBrand, loadCreator, loadInbox, pathname, role]);

  // useApi cancels its requests when the header unmounts (React's strict mode does that once
  // in development), so an unmount forgets what was read and the next mount reads again.
  useEffect(
    () => () => {
      const s = stamps.current;
      s.creator = 0;
      s.brand = 0;
      s.inbox = 0;
      s.inboxRole = null;
    },
    [],
  );

  const refreshInbox = useCallback(
    (maxAgeMs = 0) => {
      const s = stamps.current;
      if (Date.now() - s.inbox <= maxAgeMs) return;
      s.inbox = Date.now();
      void loadInbox();
    },
    [loadInbox],
  );

  const creatorData = creator.data;
  const creatorKnown = creator.response !== undefined;
  const brandData = brand.data;
  const brandKnown = brand.response !== undefined;
  const profiles = useMemo(() => {
    const out: ShellStatus["profiles"] = {};
    if (hasCreator) {
      out.CREATOR = {
        role: "CREATOR",
        known: creatorKnown,
        started: Boolean(creatorData),
        id: creatorData?.id ?? null,
        name: creatorData?.display_name || null,
        score: creatorData?.completeness.score ?? 0,
        threshold: creatorData?.completeness.publish_threshold ?? 0.6,
        published: creatorData?.status === "PUBLISHED",
      };
    }
    if (hasBrand) {
      out.BRAND = {
        role: "BRAND",
        known: brandKnown,
        started: Boolean(brandData),
        id: brandData?.id ?? null,
        name: brandData?.brand_name || null,
        score: brandData?.completeness.score ?? 0,
        threshold: brandData?.completeness.publish_threshold ?? 0.6,
        published: brandData?.status === "PUBLISHED",
      };
    }
    return out;
  }, [brandData, brandKnown, creatorData, creatorKnown, hasBrand, hasCreator]);

  // Search (A04, A05) reads the profiles from here: it needs the user's own names and ids.
  useEffect(() => {
    useShellStore.setState({ profiles });
  }, [profiles]);

  // An inbox read for the other role (just before a switch) must not show under this one.
  const data = inbox.data;
  const current = data && (data.role === role || data.role === null) ? data : undefined;

  return { profiles, inbox: current, refreshInbox };
}
