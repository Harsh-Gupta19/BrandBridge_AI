// Proposal API shapes (backend/app/schemas/proposal.py).

import type { CardAdjustment, DeliverableLine } from "@/services/Matching/types";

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

// ---- Flow 07 (from the review branch): proposals, collaborations, agreements ----

export type ProposalStatus =
  "DRAFT" | "SUBMITTED" | "REVIEWING" | "COUNTER_OFFER" | "WITHDRAWN" | "ACCEPTED" | "REJECTED";

export type CollaborationStatus =
  "ACTIVE" | "IN_PRODUCTION" | "IN_REVIEW" | "COMPLETED" | "CANCELLED";

export type Side = "BRAND" | "CREATOR";

export interface Deliverable {
  content_type: string;
  quantity: number;
  platform?: string | null;
}

export interface ProposalCreate {
  message?: string | null;
  amount?: number | null;
  deliverables?: Deliverable[];
  collaboration_model?: string;
  match_score_id?: string | null;
  /** C01: "Save draft keeps status DRAFT". */
  status?: "SUBMITTED" | "DRAFT";
  /** The AI draft the message started from; the server checks it and sets ai_assisted. */
  ai_draft_run_id?: string | null;
}

export interface CounterIn {
  amount?: number | null;
  deliverables?: Deliverable[] | null;
  message?: string | null;
}

export interface Party {
  id: string;
  name: string;
}

export interface CampaignRef {
  id: string;
  title: string;
  status: string;
}

export interface ProposalVersion {
  version_no: number;
  amount: number | null;
  currency: string;
  deliverables: Deliverable[];
  message: string | null;
  created_by_role: Side;
  created_at: string | null;
}

export interface ThreadMessage {
  id: string;
  sender_side: Side | "OTHER";
  body: string;
  created_at: string | null;
}

export interface ProposalPermissions {
  can_counter: boolean;
  can_accept: boolean;
  can_reject: boolean;
  can_withdraw: boolean;
  can_message: boolean;
}

export interface ProposalSummary {
  id: string;
  campaign: CampaignRef;
  brand: Party;
  creator: Party;
  status: ProposalStatus;
  initiated_by: Side;
  my_side: Side;
  box: "incoming" | "outgoing";
  amount: number | null;
  currency: string;
  current_version: number;
  collaboration_model: string;
  collaboration_id: string | null;
  ai_assisted: boolean;
  /** Who wrote the current version. */
  last_actor: Side;
  /** Whose move it is, from my side; NOBODY once the proposal is closed. */
  waiting_on: "ME" | "THEM" | "NOBODY";
  /** The first version's amount, shown as "15,000 -> 18,000" when it changed. */
  opening_amount: number | null;
  /** Reciprocal match of the pair when the proposal came from a ranking. */
  match: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CardLine {
  content_type: string;
  quantity: number;
  platform: string | null;
  /** Cheapest active rate for this format; null when it is not on the creator's card. */
  unit_rate: number | null;
  line_total: number | null;
}

/** Why the creator was picked: the stored score for this pair. */
export interface ProposalMatch {
  rank: number | null;
  ranked: number;
  reciprocal: number | null;
  brand_side: number | null;
  creator_side: number | null;
  evidence: { kind: string; label: string; value_text: string | null }[];
}

/** What both sides need beside the offer (mirrors ProposalContextOut). */
export interface ProposalContext {
  card_lines: CardLine[];
  /** card_lines' totals + these = card_total. */
  card_adjustments?: CardAdjustment[];
  card_total: number | null;
  cap: number | null;
  budget_max: number | null;
  starts_on: string | null;
  ends_on: string | null;
  exclusivity_days: number | null;
  exclusivity_scope: string | null;
  constraints: string[];
  geographies: string[];
  languages: string[];
  brand_industry: string | null;
  brand_city: string | null;
  brand_website: string | null;
  brand_description: string | null;
  brand_verified: boolean;
  brand_contact: string | null;
  payment_terms_days: number | null;
  creator_headline: string | null;
  creator_city: string | null;
  match: ProposalMatch | null;
}

export interface ProposalDetail extends ProposalSummary {
  message: string | null;
  deliverables: Deliverable[];
  match_score_id: string | null;
  responded_at: string | null;
  context: ProposalContext;
  versions: ProposalVersion[];
  messages: ThreadMessage[];
  permissions: ProposalPermissions;
}

export interface ProposalList {
  items: ProposalSummary[];
  counts: Record<string, number>;
}

export type Again = "YES" | "MAYBE" | "NO";

export interface RatingIn {
  rating: number;
  note?: string | null;
  again?: Again | null;
}

/** C08: my own rating (never the other side's) and the posts in the collaboration window. */
export interface Outcome {
  my_rating: number | null;
  my_note: string | null;
  my_again: Again | null;
  other_rated: boolean;
  posts: number;
  views: number | null;
  views_per_post: number | null;
  median_views: number | null;
  window_start: string | null;
  window_end: string | null;
}

export interface ClauseSource {
  kind: "PROPOSAL" | "GUIDELINE" | "PROFILE" | "TEMPLATE";
  label: string;
  /** Not from the proposal or the guidelines: neither side wrote it. */
  flagged: boolean;
}

export interface Clause {
  number: number;
  title: string;
  text: string;
  sources: ClauseSource[];
}

export interface Agreement {
  id: string;
  version: number;
  draft_text: string;
  clauses: Clause[];
  evidence_refs: Record<string, unknown>[];
  generated_by: string;
  status: string;
  brand_approved_at: string | null;
  creator_approved_at: string | null;
  created_at: string | null;
}

export interface CollaborationPermissions {
  next_status: CollaborationStatus | null;
  can_cancel: boolean;
  can_mark_paid: boolean;
  can_draft_agreement: boolean;
  can_approve_agreement: boolean;
  can_message: boolean;
}

export interface CollaborationSummary {
  id: string;
  campaign: CampaignRef;
  brand: Party;
  creator: Party;
  status: CollaborationStatus;
  my_side: Side;
  agreed_amount: number | null;
  currency: string;
  starts_on: string | null;
  ends_on: string | null;
  paid_at: string | null;
  created_at: string | null;
  agreement_status: string | null;
  /** E07 cards: who approved the latest agreement and what is to be delivered. */
  agreement_version?: number | null;
  brand_approved_at?: string | null;
  creator_approved_at?: string | null;
  deliverables?: Deliverable[];
  /** Completed collaborations only: the posts in the window against the median before. */
  views?: number | null;
  views_per_post?: number | null;
  median_views?: number | null;
}

export interface CollaborationDetail extends CollaborationSummary {
  proposal_id: string;
  deliverables: Deliverable[];
  context: ProposalContext | null;
  /** Only once completed: my own rating and the posts in the window. */
  outcome: Outcome | null;
  messages: ThreadMessage[];
  agreement: Agreement | null;
  permissions: CollaborationPermissions;
}

export interface CollaborationBoard {
  columns: Record<CollaborationStatus, CollaborationSummary[]>;
  total: number;
}

/** E08: one creator's row on the campaign results (mirrors CampaignResultRowOut). */
export interface CampaignResultRow {
  collaboration_id: string;
  creator_id: string;
  creator_name: string;
  status: CollaborationStatus;
  rank: number | null;
  match: number | null;
  amount: number | null;
  paid: boolean;
  /** Null until the collaboration is completed. */
  posts: number | null;
  views: number | null;
  views_per_post: number | null;
  /** The creator's median views before: what we expected per post. */
  median_views: number | null;
  cost_per_1k: number | null;
  my_rating: number | null;
}

export interface CampaignResults {
  campaign_id: string;
  title: string;
  status: string;
  ends_on: string | null;
  budget_max: number | null;
  committed: number;
  paid_total: number;
  completed: number;
  total: number;
  views: number | null;
  cost_per_1k: number | null;
  rows: CampaignResultRow[];
}

/** C01: one deliverable of the brief at the creator's own card. */
export interface ApplyLine {
  content_type: string;
  platform: string | null;
  quantity: number;
  unit_rate: number | null;
}

export interface ApplyCheck {
  key: "floor" | "dates" | "slots" | "exclusivity";
  status: "OK" | "WARN" | "BLOCK" | "UNKNOWN";
  value: number | null;
}

/** C01: what applying would send, and the checks before sending (mirrors ApplyContextOut). */
export interface ApplyContext {
  campaign_id: string;
  creator_id: string;
  title: string;
  brand_name: string;
  brand_industry: string | null;
  brand_city: string | null;
  starts_on: string | null;
  ends_on: string | null;
  cap: number | null;
  exclusivity_days: number | null;
  exclusivity_scope: string | null;
  constraints: string[];
  lines: ApplyLine[];
  card_adjustments?: CardAdjustment[];
  card_total: number | null;
  /** The creator's own private minimum; only they see it. */
  floor: number | null;
  slots_total: number | null;
  slots_used: number;
  checks: ApplyCheck[];
  match_score_id: string | null;
  reciprocal: number | null;
  open_proposal_id: string | null;
  draft: string;
  /** `draft` is the creator's saved draft (Save draft), not the suggested message. */
  saved_draft: boolean;
  /** B12: the brief in the brand's own words. */
  brief?: string | null;
}
