import type { CollaborationStatus, ProposalStatus } from "@/services/Proposals/types";
import common from "@/common.module.scss";

// Which shared badge colour a proposal or collaboration status wears.
export function statusBadgeClass(status: ProposalStatus | CollaborationStatus | string) {
  switch (status) {
    case "ACCEPTED":
    case "COMPLETED":
      return common.badgeSuccess;
    case "COUNTER_OFFER":
    case "IN_REVIEW":
    case "SUBMITTED":
    case "REVIEWING":
      return common.badgeWarning;
    case "REJECTED":
    case "WITHDRAWN":
    case "CANCELLED":
      return common.badgeDestructive;
    default:
      return undefined;
  }
}
