import { GraduationCap, HelpCircle, Lightbulb, Megaphone, TrendingUp } from "lucide-react";

import { languageLabel } from "@/features/creators/setup/catalog";
import type { LinkedCampaign, PostKind, WallPost } from "@/services/Wall/types";

// The icon each kind of Wall post wears.
export const KIND_ICON: Record<PostKind, typeof Lightbulb> = {
  IDEA: Lightbulb,
  OPEN_CALL: Megaphone,
  RESULT: TrendingUp,
  QUESTION: HelpCircle,
  TIP: GraduationCap,
};

/** The kinds in the order the composer shows them. */
export const POST_KINDS: PostKind[] = ["IDEA", "OPEN_CALL", "RESULT", "QUESTION", "TIP"];

/** The longest post the composer accepts. */
export const MAX_POST_LENGTH = 1000;

// "12 Oct": a date without the year, as the Wall shows windows and deadlines.
export function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}

// "15 Nov – 13 Dec", or just the one date the campaign has.
export function campaignWindow(c: LinkedCampaign) {
  return [shortDate(c.starts_on), shortDate(c.ends_on)].filter(Boolean).join(" – ");
}

// "Hindi or English": the campaign's languages by name.
export function campaignLanguages(c: LinkedCampaign) {
  return c.languages.map(languageLabel).join(" or ");
}

/**
 * An open call stops taking applications when its author closes it or when the linked
 * campaign is no longer published.
 */
export function isClosed(post: WallPost) {
  if (post.kind !== "OPEN_CALL") return false;
  if (post.status === "CLOSED") return true;
  return post.linked_campaign !== null && post.linked_campaign.status !== "PUBLISHED";
}

export type GuidelineFlag = "phone" | "fee";

/**
 * The community-guideline check a post goes through before it is sent: a phone number, or an
 * amount of money. Plain pattern matching; nothing leaves the browser.
 */
export function guidelineFlags(text: string): GuidelineFlag[] {
  const flags: GuidelineFlag[] = [];
  // Ten or more digits in a row, allowing spaces, dashes and a leading +91.
  if (/(?:\+?\d[\s-]?){10,}/.test(text)) flags.push("phone");
  if (/(?:₹|\brs\.?\s?|\binr\s?)\s?\d/i.test(text)) flags.push("fee");
  return flags;
}
