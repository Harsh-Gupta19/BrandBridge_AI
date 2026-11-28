import { trans } from "@/i18n";
import type { RoleProfileSummary } from "@/services/Auth/types";

const STATUSES = ["NOT_STARTED", "DRAFT", "PUBLISHED"] as const;
type KnownStatus = (typeof STATUSES)[number];

function isKnownStatus(status: string | null): status is KnownStatus {
  return STATUSES.includes(status as KnownStatus);
}

/** "BRAND · in progress · 45% set up", or "CREATOR · not started" (no profile yet, or 0 % done,
 * as the Home card says). */
export function profileLine(profile: RoleProfileSummary) {
  const role = trans(`roleSwitcher.roleCaps.${profile.role}`);
  if (
    profile.profile_id === null ||
    profile.status === "NOT_STARTED" ||
    profile.completeness <= 0 ||
    !isKnownStatus(profile.status)
  ) {
    return trans("roleSwitcher.notStarted", { role });
  }
  return trans("roleSwitcher.progress", {
    role,
    status: trans(`roleSwitcher.status.${profile.status}`),
    percent: Math.round(profile.completeness * 100),
  });
}

/** The profile's name, or "Your creator profile" before it has one. */
export function profileName(profile: RoleProfileSummary) {
  return (
    profile.display_name ??
    trans("roleSwitcher.unnamed", { role: trans(`roleSwitcher.roleNoun.${profile.role}`) })
  );
}
