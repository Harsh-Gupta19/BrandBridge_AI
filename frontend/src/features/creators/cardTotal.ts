import type { RateCardItem } from "@/services/Creators/types";

/**
 * The creator's card price for a bundle: the cheapest offered row for each deliverable, summed.
 * Null when the bundle is empty or one deliverable has no price on the card (never a guess).
 *
 * Mirrors the server's `card_total` (backend/app/services/invite_drafts.py), which prices the
 * same ask on the campaign detail and apply screens: a deliverable is matched to the rate rows
 * by its content type (INSTAGRAM_REEL -> REEL, YOUTUBE_SHORT -> SHORT). Matching by format would
 * price a Post at the Story's rate, because both live under "Post and Story" on the card.
 */
export function bundleTotal(rates: RateCardItem[], deliverables: string[]): number | null {
  if (!deliverables.length) return null;
  let total = 0;
  for (const d of deliverables) {
    const wanted = d.toUpperCase().split("_").pop();
    const prices = rates
      .filter((r) => r.offered && r.rate_amount != null && r.content_type === wanted)
      .map((r) => r.rate_amount as number);
    if (!prices.length) return null;
    total += Math.min(...prices);
  }
  return total;
}
