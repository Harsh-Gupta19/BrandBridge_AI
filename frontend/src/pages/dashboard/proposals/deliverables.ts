import { trans } from "@/i18n";
import type { Deliverable } from "@/services/Proposals/types";

// "Reel", "Story" for a stored content type such as INSTAGRAM_REEL; unknown types as stored.
export function deliverableLabel(contentType: string): string {
  const key = `creatorView.deliverable.${contentType}`;
  const label = trans(key as never);
  // A type with no label comes back as the key itself: show the stored type instead.
  return label && label !== key ? label : contentType;
}

// "1 Reel + 2 Story" from the stored deliverables.
export function describeDeliverables(items: Deliverable[]) {
  return items.map((d) => `${d.quantity} ${deliverableLabel(d.content_type)}`).join(" + ");
}
