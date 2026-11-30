import type { InviteCreator } from "@/services/Proposals/types";

/**
 * A saved draft whose amount is not the creator's card price today (a draft saved before the
 * card-price rule, or before their rates changed). The amount may have been typed by the brand,
 * so E05 keeps it as it is and offers the card price in one click instead; `amount` is what the
 * row holds now (once changed, the note goes).
 */
export function draftOffCard(item: InviteCreator, amount: string): boolean {
  const { draft_amount: draft, card_total: card } = item;
  return (
    draft != null &&
    card != null &&
    Math.round(draft) !== Math.round(card) &&
    Number(amount) === Math.round(draft)
  );
}
