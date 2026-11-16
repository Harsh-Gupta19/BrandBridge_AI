import { HelpCircle, Lightbulb, Megaphone, TrendingUp } from "lucide-react";

import type { PostKind } from "@/services/Wall/types";

// The icon each kind of Wall post wears.
export const KIND_ICON: Record<PostKind, typeof Lightbulb> = {
  IDEA: Lightbulb,
  OPEN_CALL: Megaphone,
  RESULT: TrendingUp,
  QUESTION: HelpCircle,
};

// "12 Oct": a date without the year, as the Wall shows windows and deadlines.
export function shortDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
}
