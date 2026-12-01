// LangChain chain API shapes used by the screens (backend/app/schemas/ai.py).

/** E02 "In a sentence". `source` "template" means the AI sentence is not shown (the AI was off,
 * failed, or a number did not check out): the screen then shows the evidence list only. */
export interface MatchExplanation {
  summary: string;
  /** How many numbers in the sentence were checked against the real figures. */
  numbers_checked: number;
  source: "ai" | "template";
  note: string | null;
  prompt_version: string;
  cache_hit: boolean;
  run_id: string | null;
}

/** B12 "The brief in short". `source` "template" means there are no points to show (AI off or
 * failed, no brief, or a number did not check out): the screen then shows the brief only. */
export interface BriefSummary {
  points: string[];
  numbers_checked: number;
  source: "ai" | "template";
  note: string | null;
  prompt_version: string;
  cache_hit: boolean;
  run_id: string | null;
}

/** E05 / C01 message draft. `source` "template" means the AI draft was not used (off, failed,
 * or a number did not check out) and this is the plain letter. Never saved or sent. */
export interface ProposalDraft {
  sender: "brand" | "creator";
  subject: string;
  message: string;
  source: "ai" | "template";
  note: string | null;
  prompt_version: string;
  guideline_sources: string[];
  sent: false;
  run_id: string | null;
}

// ---- LangGraph campaign-match flow (backend/app/schemas/ai_workflow.py) ----

export type RunState =
  | "running"
  | "needs_confirmation"
  | "waiting_for_approval"
  | "approved"
  | "rejected"
  | "completed"
  | "failed";

export interface CampaignMatchRun {
  run_id: string;
  campaign_id: string | null;
  state: RunState;
  /** DRAFT proposals saved on approval: not submitted, not sent. */
  drafts: { proposal_id: string }[];
  errors: string[];
}
