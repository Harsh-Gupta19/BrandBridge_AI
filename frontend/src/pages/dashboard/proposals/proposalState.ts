import type { ProposalSummary, Side } from "@/services/Proposals/types";
import common from "@/common.module.scss";

export type StateKey =
  | "draft"
  | "needsYou"
  | "countered"
  | "waiting"
  | "youCountered"
  | "accepted"
  | "youDeclined"
  | "theyDeclined"
  | "youWithdrew"
  | "theyWithdrew";

// The plain-language state of a proposal from my side (C03 "State" column).
export function proposalState(p: ProposalSummary): StateKey {
  const mine = p.last_actor === p.my_side;
  switch (p.status) {
    case "DRAFT":
      return "draft";
    case "ACCEPTED":
      return "accepted";
    // Only the side that did not write the current version can reject it.
    case "REJECTED":
      return mine ? "theyDeclined" : "youDeclined";
    // Only the side that wrote the current version can withdraw it.
    case "WITHDRAWN":
      return mine ? "youWithdrew" : "theyWithdrew";
    case "COUNTER_OFFER":
      return mine ? "youCountered" : "countered";
    default:
      return mine ? "waiting" : "needsYou";
  }
}

export function stateBadgeClass(state: StateKey): string | undefined {
  switch (state) {
    case "needsYou":
    case "countered":
      return common.badgeDestructive;
    case "waiting":
    case "youCountered":
      return common.badgeWarning;
    case "accepted":
      return common.badgeSuccess;
    default:
      return undefined;
  }
}

// Who made the last move and what it was (C03 "Last move").
export function lastMove(p: ProposalSummary): { actor: Side; verb: string } {
  const other: Side = p.last_actor === "BRAND" ? "CREATOR" : "BRAND";
  switch (p.status) {
    case "ACCEPTED":
      return { actor: other, verb: "accepted" };
    case "REJECTED":
      return { actor: other, verb: "declined" };
    case "WITHDRAWN":
      return { actor: p.last_actor, verb: "withdrew" };
    case "COUNTER_OFFER":
      return { actor: p.last_actor, verb: "countered" };
    default:
      return { actor: p.last_actor, verb: p.last_actor === "BRAND" ? "invited" : "applied" };
  }
}
