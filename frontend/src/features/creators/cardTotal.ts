import { Deliverable } from "@/services/Campaigns/types";
import { RateFormat, type RateCardItem } from "@/services/Creators/types";

// Which rate-card rows price each deliverable a campaign asks for.
const RATE_FOR_DELIVERABLE: Record<Deliverable, RateFormat[]> = {
  [Deliverable.InstagramReel]: [RateFormat.InstagramReel],
  [Deliverable.InstagramStory]: [RateFormat.InstagramPostAndStory],
  [Deliverable.InstagramPost]: [RateFormat.InstagramPostAndStory, RateFormat.InstagramCarousel],
  [Deliverable.YouTubeVideo]: [RateFormat.YouTubeLongForm],
  [Deliverable.YouTubeShort]: [RateFormat.YouTubeShorts],
  [Deliverable.BlueskyPost]: [RateFormat.BlueskyPost],
};

/**
 * The creator's card price for a bundle: the cheapest offered row for each deliverable, summed.
 * Null when the bundle is empty or one deliverable has no price on the card (never a guess).
 */
export function bundleTotal(rates: RateCardItem[], deliverables: string[]): number | null {
  if (!deliverables.length) return null;
  let total = 0;
  for (const d of deliverables) {
    const formats = RATE_FOR_DELIVERABLE[d as Deliverable] ?? [];
    const prices = rates
      .filter((r) => r.offered && r.rate_amount != null && formats.includes(r.format))
      .map((r) => r.rate_amount as number);
    if (!prices.length) return null;
    total += Math.min(...prices);
  }
  return total;
}
