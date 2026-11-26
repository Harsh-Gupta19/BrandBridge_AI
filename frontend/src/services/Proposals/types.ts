// Proposal API shapes (backend/app/schemas/proposal.py).

import type { DeliverableLine } from "@/services/Matching/types";

/** One shortlisted creator on E05 Invite the shortlist. */
export interface InviteCreator {
  creator_id: string;
  display_name: string;
  rank: number | null;
  reciprocal_score: number | null;
  match_score_id: string | null;
  /** The campaign's deliverables at the creator's own card ("Their card"); null when a
   * deliverable has no rate on their card. */
  card_total: number | null;
  /** A plain first message from the campaign terms, used when the AI draft is off or fails. */
  template_message: string;
  /** Already has an open proposal with this campaign: shown, not sendable. */
  open_proposal: boolean;
  /** A saved, unsent invitation (Save as draft) to continue from. */
  draft_proposal_id: string | null;
  draft_amount: number | null;
  draft_message: string | null;
  /** The saved draft started from the AI (the LangGraph flow saves its drafts this way). */
  draft_ai_assisted: boolean;
}

export interface InvitePage {
  campaign_id: string;
  title: string;
  /** Invitations are sent only for a published campaign; before that they can be saved. */
  published: boolean;
  deliverables: DeliverableLine[];
  starts_on: string | null;
  ends_on: string | null;
  /** The brief's cap per creator: an offer above it is blocked. */
  cap: number | null;
  budget_max: number | null;
  creators: InviteCreator[];
  unknown_creator_ids: string[];
}

export interface InvitationIn {
  creator_id: string;
  amount: number | null;
  message: string | null;
  /** DRAFT saves it unsent (Save as draft); SUBMITTED sends it. */
  status: "SUBMITTED" | "DRAFT";
  /** The AI draft the message started from; the server checks it and sets ai_assisted. */
  ai_draft_run_id: string | null;
}

export interface Invitation {
  proposal_id: string;
  creator_id: string;
  status: string;
  current_version: number;
  amount: number | null;
  ai_assisted: boolean;
  match_score_id: string | null;
  created_at: string | null;
}

/** The message box limit; the API refuses longer messages. The AI draft can be this long. */
export const MESSAGE_LIMIT = 2000;
