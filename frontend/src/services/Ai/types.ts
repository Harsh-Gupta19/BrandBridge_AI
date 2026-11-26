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
