import { paths } from "@/app/paths";
import { trans } from "@/i18n";
import type { NotificationItem } from "@/services/Notifications/types";

// The words and the link of one notification (A06), from its kind and data.

export type NotificationRole = "BRAND" | "CREATOR" | null;

/** "Kabita Singh" -> "KS", "Taj" -> "TA". */
export function nameInitials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? words[0]?.[1] ?? "")).toUpperCase();
}

/** "Meera Iyer applied": what happened, from the item's kind and status. */
export function notificationHeadline(item: NotificationItem, role: NotificationRole): string {
  const actor = item.actor || trans("notifications.someone");
  if (item.kind === "PROPOSAL") {
    if (item.status === "COUNTER_OFFER")
      return trans("notifications.headline.proposalCountered", { actor });
    if (item.status === "SUBMITTED")
      return role === "CREATOR"
        ? trans("notifications.headline.proposalInvited", { actor })
        : trans("notifications.headline.proposalApplied", { actor });
    return trans("notifications.headline.proposalWaiting", { actor });
  }
  return trans(`notifications.headline.${item.kind}`, { actor });
}

/**
 * The page a notification opens. Null when its object is gone (no id left to open), which the
 * row shows greyed as "no longer available".
 */
export function notificationTarget(item: NotificationItem): string | null {
  if (item.target_kind === "WALL_ME") return paths.dashboard.wallMe;
  const id = item.target_id;
  if (!id) return null;
  switch (item.target_kind) {
    case "PROPOSAL":
      return paths.dashboard.proposalDetail(id);
    case "COLLABORATION":
      return paths.dashboard.collaborationDetail(id);
    case "WALL_POST":
      return paths.dashboard.wallPost(id);
    case "OPPORTUNITY":
      return paths.dashboard.opportunityDetail(id);
  }
}
