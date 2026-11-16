import { trans } from "@/i18n";
import type { Deliverable } from "@/services/Proposals/types";

// "Reel", "Story" for a stored content type such as INSTAGRAM_REEL; unknown types as stored.
export function deliverableLabel(contentType: string): string {
  return trans(`creatorView.deliverable.${contentType}` as never) || contentType;
}

// "1 Reel + 2 Story" from the stored deliverables.
export function describeDeliverables(items: Deliverable[]) {
  return items.map((d) => `${d.quantity} ${deliverableLabel(d.content_type)}`).join(" + ");
}
